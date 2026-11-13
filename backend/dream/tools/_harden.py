"""harden() — wrap every tool so an exception becomes an ordinary tool error returned to
the model, never an unhandled crash that kills the whole worker run.

Mirrors ScopeWeaver's guardPanic (applied to every tool the agent can reach): a bad tool
call should cost one step + an error message the model can react to, not the entire intent.

It also applies ScopeWeaver's actool.Capture valve: every tool result is bounded by
CONFIG.tool_output_chars. An over-limit result is spilled full to cmd-output/ with a
head+pointer (read_file recovers the rest), so no single tool — even one that forgets to
spill its own body — can dump an unbounded payload into the agent's context.
"""
from __future__ import annotations

import functools
import json

from ..config import CONFIG
from ..execution import tool_block_reason


def _cap_output(result, name: str, workdir):
    """Bound one tool result. Under the limit it is returned unchanged (type preserved);
    over the limit it becomes a capped string — spilled full when a workdir is available,
    otherwise a head+tail cut (Weaver Capture without a ToolOutputDir)."""
    if isinstance(result, str):
        text = result
    else:
        try:
            text = json.dumps(result, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return result
    limit = CONFIG.tool_output_chars
    if limit <= 0 or len(text) <= limit:
        return result
    if workdir:
        from ._spill import spill
        return spill(text, workdir, f"tool-{name}")
    head = limit * 2 // 3
    tail = limit - head
    return (text[:head]
            + f"\n…[truncated: {len(text)} chars total; no workdir to spill the rest]…\n"
            + text[-tail:])


def _wrap(coro, name: str, workdir):
    from ..recovery import current_owner
    owner = current_owner()
    @functools.wraps(coro)
    async def wrapped(*args, **kwargs):
        from ..recovery import verify_owner
        if owner is not None:
            await owner.verify()
        else:
            await verify_owner()
        blocked = tool_block_reason(name)
        if blocked:
            return f"[blocked] {blocked}"
        try:
            return _cap_output(await coro(*args, **kwargs), name, workdir)
        except Exception as e:  # noqa: BLE001 — turn any failure into a tool error
            return (f"[tool {name} failed] {type(e).__name__}: {str(e)[:300]}. "
                    "This did NOT crash the run — adjust the arguments or try another approach.")
    return wrapped


def harden(tools: list, workdir: str | None = None) -> list:
    """Replace each tool's coroutine with an exception-catching, output-bounding wrapper
    (in place). workdir enables full-output spilling; without it the valve head+tail cuts."""
    for t in tools:
        coro = getattr(t, "coroutine", None)
        if coro is not None:
            try:
                t.coroutine = _wrap(coro, getattr(t, "name", "tool"), workdir)
            except Exception:  # noqa: BLE001 — if a tool can't be wrapped, leave it as-is
                pass
        func = getattr(t, "func", None)
        if func is not None:
            from ..recovery import current_owner, OwnershipLost
            owner = current_owner()
            @functools.wraps(func)
            def guarded(*args, _func=func, _name=getattr(t, "name", "tool"), _owner=owner, **kwargs):
                if _owner is not None and not _owner.live():
                    raise OwnershipLost('tool belongs to an expired task owner')
                blocked = tool_block_reason(_name)
                if blocked:
                    return f"[blocked] {blocked}"
                return _cap_output(_func(*args, **kwargs), _name, workdir)
            t.func = guarded
    return tools