"""Shell + sleep tools — the command-execution tools (Bash/Sleep).

run_command is the worker's "hands". Every command passes the Guard first (denylist +
approve/deny/allow), runs in the agent's working directory with a timeout, and is logged as
activity so other workers can reuse it.

Authorization: use only against systems you own or are explicitly authorized to test, and
prefer running the whole system inside an isolated container/VM.
"""
from __future__ import annotations

import asyncio
import os
from typing import Optional

from langchain_core.tools import StructuredTool

from ..config import CONFIG
from ..guard import get_guard
from ..proxy import proxy_env
from ._spill import spill

_SLEEP_CAP = 30.0


def make_shell_tools(store, intent_id: Optional[int], workdir: str) -> list:
    os.makedirs(workdir, exist_ok=True)

    async def run_command(command: str) -> dict:
        """Run a shell command in the working dir (authorized targets only; guard-gated)."""
        ok, reason = await get_guard().authorize(command)
        if not ok:
            return {"blocked": True, "reason": reason}
        # Route subprocess HTTP(S) through the recording proxy + trust its CA, so curl/tools
        # traffic is captured as evidence (empty when the proxy is off).
        pe = proxy_env()
        env = {**os.environ, **pe} if pe else None
        try:
            proc = await asyncio.create_subprocess_shell(
                command, cwd=workdir, env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), CONFIG.command_timeout)
            rc, timed_out = proc.returncode, False
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            out, rc, timed_out = b"", None, True
        full = out.decode("utf-8", errors="replace")
        if store is not None:
            # Keep the full output (capped) in the activity log for cross-worker reuse;
            # the model sees a head slice with a read_file pointer for the rest.
            await store.append_activity("worker", "tool_use", f"$ {command}",
                                        full[:50_000], node_id=intent_id)
        return {"exit_code": rc, "timed_out": timed_out, "output": spill(full, workdir, "cmd")}

    async def sleep(seconds: float) -> str:
        await asyncio.sleep(min(float(seconds), _SLEEP_CAP))
        return f"slept {min(float(seconds), _SLEEP_CAP)}s"

    tools = [
        StructuredTool.from_function(coroutine=sleep, name="sleep",
            description="Pause briefly (e.g. before re-checking an async result)."),
    ]
    if CONFIG.command_enabled:
        tools.insert(0, StructuredTool.from_function(
            coroutine=run_command, name="run_command",
            description="Run a shell command in the working dir (authorized targets only; "
                        "guard-gated, with a timeout)."))
    return tools
