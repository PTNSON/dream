"""Shell + sleep tools — the command-execution tools (Bash/Sleep).

run_command is the worker's "hands". Every command passes the Guard first (denylist +
approve/deny/allow), runs in the agent's working directory, and is logged as activity so
other workers can reuse it. A command that outlives its timeout keeps running in the
background (bgtasks) and is followed with TaskOutput.

Authorization: use only against systems you own or are explicitly authorized to test, and
prefer running the whole system inside an isolated container/VM.
"""
from __future__ import annotations

import asyncio
import math
import os
from typing import Optional

from langchain_core.tools import StructuredTool

from .. import bgtasks
from ..config import CONFIG
from ..execution import require_actions
from ..guard import get_guard
from ..recovery import verify_owner
from ..proxy import proxy_env
from ._spill import spill

_SLEEP_CAP = 30.0
_WAIT_CAP = 60.0

RUN_COMMAND_DESC = ("Run one shell command in the working dir (authorized targets only; "
                    "guard-gated). A long command is not lost at the timeout: it keeps running "
                    "in the background and you get a task_id. Set run_in_background=true yourself "
                    "for a known long run (full scans, large fuzzing). Follow it with "
                    "TaskOutput(task_id), stop it with TaskStop. Background commands are killed "
                    "when this intent ends.")
TASK_OUTPUT_DESC = (
    "Read the output of a background command: one started with Bash(run_in_background=true) "
    "or one that outlived the Bash timeout. Pass its task_id. Incremental: only text after "
    "your last read is returned; continue with the returned cursor (has_more=true means more "
    "is already waiting). wait_seconds (up to 60) blocks until the command exits or prints "
    "something, which replaces sleep-and-recheck loops. status=running means call again "
    "later; exited/killed is final and carries exit_code. Reading saves nothing: record what "
    "you learn (insert_asset/record_fact/report_finding). output_file holds the full text for "
    "Grep/Read. Called without task_id, lists the background tasks.")
TASK_STOP_DESC = ("Stop a running background command by task_id and get the output it produced "
                  "after cursor (pass your last TaskOutput cursor; has_more/output_file as in TaskOutput).")

# Shell-hint mechanism: non-callable kind="shell" rows in registry_custom_tools
# (DB-editable, bound per agent) appended to run_command's description at assembly —
# the kind="shell" model. No catalog is seeded: the installed CLIs are already
# listed in each web-* skill's description, which the worker's system prompt carries.
# Operators can still add their own hints via the System UI.
_HINT_PREAMBLE = (
    "These specialized CLI tools are installed and run directly via the Bash tool (one "
    "command per call). Each line says WHAT a tool is for and which skill carries its "
    "flags and this environment's wordlist paths. When your intent calls for one of these "
    "jobs, PREFER the matching specialized tool over a hand-rolled curl/python loop, and "
    "load the skill named on its line with skill(name) to get this environment's wordlist "
    "paths, scoping/anti-loop discipline, and how to record results.")
_HINT_CLOSER = ("Match the tool to the job: for specialized work (directory/parameter "
                "fuzzing, CVE scanning, SQLi/XSS/SSTI, fingerprinting) use the specialized "
                "CLI and load its skill rather than improvising with curl. curl/wget stay "
                "fine for simple one-off HTTP checks.")


def compose_run_command_description(hints) -> str:
    """run_command's base description plus DB-sourced shell-hint rows.

    hints: ordered list of mappings with 'key' and 'description'. Empty → base only.
    """
    if not hints:
        return RUN_COMMAND_DESC
    lines = "\n".join(f"- {h['key']}: {h['description']}" for h in hints)
    return f"{RUN_COMMAND_DESC}\n\n{_HINT_PREAMBLE}\n\n{lines}\n\n{_HINT_CLOSER}"


def make_shell_tools(store, intent_id: Optional[int], workdir: str, role: str = "worker") -> list:
    os.makedirs(workdir, exist_ok=True)

    book = bgtasks.book_for(workdir, store, intent_id, role)

    async def record(summary, output):
        if store is not None:
            await store.append_activity(role, "tool_use", summary, output[:50_000],
                                        node_id=intent_id)

    async def run_command(command: str, run_in_background: bool = False) -> dict:
        """Run a shell command in the working dir (authorized targets only; guard-gated)."""
        require_actions()
        ok, reason = await get_guard().authorize(command)
        if not ok:
            return {"blocked": True, "reason": reason}
        if run_in_background and not intent_id:
            return {"error": "run_in_background needs an owning intent; run the command normally."}
        # Route subprocess HTTP(S) through the recording proxy + trust its CA, so curl/tools
        # traffic is captured as evidence (empty when the proxy is off).
        pe = proxy_env()
        env = {**os.environ, **pe} if pe else None
        if CONFIG.browser_enabled and store is not None and intent_id is not None:
            from ..browser_runtime import BrowserRun
            browser = BrowserRun(store, intent_id, workdir)
            browser.prepare()
            env = {**os.environ, **(env or {}), **browser.environment(cli=True)}
        try:
            await verify_owner()
            require_actions()  # Approval may have waited until after the budget expired.
            job = await book.start(command, workdir, env)
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}
        if run_in_background:
            job.detached = True
            await record(f"$ {command}", f"[running in background as {job.id}]")
            return {"task_id": job.id, "status": "running",
                    "output_file": os.path.relpath(job.path, workdir)}
        timed_out = False
        try:
            await asyncio.wait_for(job.done.wait(), CONFIG.command_timeout)
        except asyncio.TimeoutError:
            # Only a run that owns the command can clean it up later; others keep the kill.
            if not intent_id or job.done.is_set():
                await book.stop(job, "command timeout")
                timed_out = True
            else:
                job.detached = True
                await record(f"$ {command}", book.text(job)[:50_000])
                partial, cursor, more = book.read(job, 0)
                return {"exit_code": None, "timed_out": True, "task_id": job.id,
                        "cursor": cursor, "has_more": more,
                        "output_file": os.path.relpath(job.path, workdir), "output": partial,
                        "note": (f"Still running in the background as {job.id} after "
                                 f"{int(CONFIG.command_timeout)}s. Keep working; continue "
                                 f"reading with TaskOutput(task_id=\"{job.id}\", cursor={cursor}).")}
        except asyncio.CancelledError:
            # Nobody will read this job again: wait for it to end, then drop it and its file.
            try:
                await asyncio.shield(book.stop(job, "run cancelled"))
            finally:
                book.release(job)
            raise
        full = book.release(job)
        await record(f"$ {command}", full[:50_000])
        return {"exit_code": job.exit_code, "timed_out": timed_out,
                "output": spill(full, workdir, "cmd")}

    async def task_output(task_id: str = "", cursor: int = 0, wait_seconds: float = 0) -> dict:
        """Read what a background command printed since the last read."""
        if not (task_id or "").strip():
            return {"tasks": [{"task_id": j.id, "status": j.status, "command": j.command[:200]}
                              for j in book.jobs.values()]}
        job = book.get(task_id)
        if job is None:
            return {"error": f"no background task '{task_id}' here; call TaskOutput without "
                             "task_id to list them."}
        text, cursor, more = await book.read_when_new(
            job, int(cursor), min(float(wait_seconds), _WAIT_CAP))
        return {"task_id": job.id, "status": job.status, "exit_code": job.exit_code,
                "cursor": cursor, "has_more": more, "note": job.note,
                "output_file": os.path.relpath(job.path, workdir), "output": text}

    async def task_stop(task_id: str, cursor: int = 0) -> dict:
        """Stop a running background command."""
        job = book.get(task_id)
        if job is None:
            return {"error": f"no background task '{task_id}' here."}
        if job.status == "running":
            await book.stop(job, "stopped by TaskStop")
        text, cursor, more = book.read(job, int(cursor))
        return {"task_id": job.id, "status": job.status, "exit_code": job.exit_code,
                "cursor": cursor, "has_more": more, "note": job.note,
                "output_file": os.path.relpath(job.path, workdir), "output": text}

    async def sleep(seconds: float) -> str:
        seconds = float(seconds)
        if math.isnan(seconds):
            return "error: seconds must be a number"
        seconds = min(max(seconds, 0.0), _SLEEP_CAP)
        await asyncio.sleep(seconds)
        return f"slept {seconds}s"

    tools = [
        StructuredTool.from_function(coroutine=sleep, name="sleep",
            description="Pause briefly (e.g. before re-checking an async result)."),
    ]
    if CONFIG.command_enabled:
        tools[:0] = [
            StructuredTool.from_function(coroutine=run_command, name="Bash",
                                         description=RUN_COMMAND_DESC),
            StructuredTool.from_function(coroutine=task_output, name="TaskOutput",
                                          description=TASK_OUTPUT_DESC),
            StructuredTool.from_function(coroutine=task_stop, name="TaskStop",
                                         description=TASK_STOP_DESC),
        ]
    return tools
