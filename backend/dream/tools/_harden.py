"""harden() — wrap every tool so an exception becomes an ordinary tool error returned to
the model, never an unhandled crash that kills the whole worker run.

Mirrors ScopeWeaver's guardPanic (applied to every tool the agent can reach): a bad tool
call should cost one step + an error message the model can react to, not the entire intent.
"""
from __future__ import annotations

import functools

from ..execution import tool_block_reason


def _wrap(coro, name: str):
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
            return await coro(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 — turn any failure into a tool error
            return (f"[tool {name} failed] {type(e).__name__}: {str(e)[:300]}. "
                    "This did NOT crash the run — adjust the arguments or try another approach.")
    return wrapped


def harden(tools: list) -> list:
    """Replace each tool's coroutine with an exception-catching wrapper (in place)."""
    for t in tools:
        coro = getattr(t, "coroutine", None)
        if coro is not None:
            try:
                t.coroutine = _wrap(coro, getattr(t, "name", "tool"))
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
                return _func(*args, **kwargs)
            t.func = guarded
    return tools
