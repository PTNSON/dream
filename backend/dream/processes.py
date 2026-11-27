"""Run one command and own its children through timeout/cancellation."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import signal
import subprocess
import sys


def kill_command(proc):
    if os.name == "nt":
        # Killing the supervisor closes its job handle, which kills its whole tree.
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


async def spawn_command(command: str, workdir: str, env: dict | None):
    """Start one command in its own process group, stdout+stderr on a single pipe."""
    # Unbuffered child stdout: a timeout kill then still yields the partial output
    # (Python fully buffers stdout when it is a pipe, losing the last chunk otherwise).
    env = {**(env if env is not None else os.environ), "PYTHONUNBUFFERED": "1"}
    kwargs = dict(cwd=workdir, env=env, stdout=asyncio.subprocess.PIPE,
                  stderr=asyncio.subprocess.STDOUT)
    if os.name == "nt":
        spawn = asyncio.create_task(asyncio.create_subprocess_exec(
            sys.executable, str(Path(__file__).with_name("_windows_command.py")), command,
            creationflags=subprocess.CREATE_NO_WINDOW, **kwargs))
    else:
        spawn = asyncio.create_task(asyncio.create_subprocess_shell(
            command, start_new_session=True, **kwargs))
    try:
        return await asyncio.shield(spawn)
    except asyncio.CancelledError:
        proc = await spawn  # Never lose a process created concurrently with cancellation.
        kill_command(proc)
        try:
            await asyncio.wait_for(proc.communicate(), 5)
        except asyncio.TimeoutError:
            pass
        raise


async def run_shell(command: str, workdir: str, env: dict | None, timeout: float) -> tuple:
    proc = await spawn_command(command, workdir, env)
    output = asyncio.create_task(proc.communicate())

    async def cleanup():
        kill_command(proc)
        try:
            return await asyncio.wait_for(asyncio.shield(output), 5)
        except asyncio.TimeoutError:
            output.cancel()
            await asyncio.gather(output, return_exceptions=True)
            return b"", None

    try:
        out, _ = await asyncio.wait_for(asyncio.shield(output), timeout)
        return proc.returncode, out, False
    except asyncio.TimeoutError:
        out, _ = await cleanup()
        return proc.returncode, out, True
    except asyncio.CancelledError:
        await asyncio.shield(cleanup())
        raise
    finally:
        # Also remove background children that closed stdout before the shell exited.
        kill_command(proc)
