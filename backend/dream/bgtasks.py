"""Background jobs: commands whose output streams to a file, so a command can outlive the
Bash call that started it.

Every Bash command is a Job. While awaited it behaves like a normal command; when the
worker stops waiting (run_in_background, or the command timeout) the job keeps running and
its output stays readable with a cursor. Jobs belong to the working directory of the run
that started them; the engine closes that directory's jobs when the intent ends.
"""
from __future__ import annotations

import asyncio
import codecs
import logging
import os
import time
import uuid

from .config import CONFIG
from .processes import kill_command, spawn_command
from .recovery import OwnershipLost

log = logging.getLogger("dream.bgtasks")

_READ_CAP = 16_000
_DRAIN_SECONDS = 5
_EXIT_GRACE = 1.0
# A stopped job drains its copy and exit (each up to _DRAIN_SECONDS), then records itself.
_CLOSE_WAIT_SECONDS = 3 * _DRAIN_SECONDS

_books: dict[str, "JobBook"] = {}
_closing: set[asyncio.Task] = set()


def book_for(workdir, store=None, node_id=None, role: str = "worker") -> "JobBook":
    key = os.path.abspath(workdir)
    book = _books.get(key)
    if book is None:
        book = _books[key] = JobBook(key, store, node_id, role)
    elif store is not None:
        # The latest run in this directory records the jobs (an earlier Store may be stale).
        book.store, book.node_id, book.role = store, node_id, role
    return book


def close_dir(workdir) -> int:
    """Stop every job started under workdir (its owning intent has ended)."""
    book = _books.pop(os.path.abspath(workdir), None)
    return book.close() if book is not None else 0


async def close_dir_and_wait(workdir, timeout: float = _CLOSE_WAIT_SECONDS) -> int:
    """close_dir, then wait for the stopped jobs to finish and record themselves.

    Call it while the run's TaskOwner is still held: a job that records after the owner
    is released hits OwnershipLost and its output never reaches the activity log.
    """
    book = _books.get(os.path.abspath(workdir))
    tasks = [job.task for job in book.jobs.values()] if book is not None else []
    running = close_dir(workdir)
    if tasks:
        await asyncio.wait(tasks, timeout=timeout)
    return running


def _file_text(path) -> str:
    try:
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _char_boundary(data: bytes, count: int) -> int:
    """Byte offset right after the first `count` characters of data."""
    if data[:count].isascii():
        return count
    decode = codecs.getincrementaldecoder("utf-8")(errors="replace")
    produced = fed = 0
    while fed < len(data) and produced < count:
        step = len(decode.decode(data[fed:fed + 1]))
        # An invalid sequence is flushed together with the next byte's own character
        # (b"\xc3a" -> "�a"): stop before that byte rather than skip its character.
        if produced + step > count:
            break
        produced += step
        fed += 1
    return fed


class Job:
    def __init__(self, command: str, out_dir: str):
        self.id = "bg-" + uuid.uuid4().hex[:8]
        self.command = command
        self.path = os.path.join(out_dir, f"{self.id}.txt")
        self.status = "running"
        self.exit_code = None
        self.note = ""
        self.detached = False
        self.stop_requested = False
        self.done = asyncio.Event()
        self.updated = asyncio.Event()


class JobBook:
    def __init__(self, workdir: str, store=None, node_id=None, role: str = "worker"):
        self.workdir = workdir
        self.store, self.node_id, self.role = store, node_id, role
        self.jobs: dict[str, Job] = {}

    def get(self, task_id: str) -> Job | None:
        return self.jobs.get((task_id or "").strip())

    async def start(self, command: str, workdir: str, env: dict | None) -> Job:
        out_dir = os.path.join(workdir, "cmd-output")
        os.makedirs(out_dir, exist_ok=True)
        job = Job(command, out_dir)
        job.proc = await spawn_command(command, workdir, env)
        self.jobs[job.id] = job
        job.task = asyncio.create_task(self._pump(job))
        return job

    async def _pump(self, job):
        try:
            await self._run(job)
        except asyncio.CancelledError:
            kill_command(job.proc)
            raise
        except Exception:  # noqa: BLE001
            log.exception("[%s] output stream failed", job.id)
            job.note = job.note or "output stream failed"
            kill_command(job.proc)
        finally:
            job.exit_code = job.proc.returncode
            job.status = "exited" if job.exit_code is not None and not job.stop_requested else "killed"
            job.done.set()
            job.updated.set()
            await self._record(job)

    async def _run(self, job):
        copy = asyncio.create_task(self._copy(job))
        exited = asyncio.create_task(job.proc.wait())
        try:
            cap = CONFIG.bg_timeout if CONFIG.bg_timeout > 0 else None
            deadline = None if cap is None else time.monotonic() + cap
            pending = {copy, exited}
            # Output can end long before the command does (`tool -o out.txt > /dev/null`):
            # only its exit, the hard cap or a failed copy ends the job.
            while exited in pending:
                timeout = None if deadline is None else max(0.0, deadline - time.monotonic())
                done, pending = await asyncio.wait(pending, timeout=timeout,
                                                   return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    job.stop_requested = True
                    job.note = f"stopped: it exceeded the {int(cap)}s hard cap for a background command"
                    break
                if copy in done and copy.exception() is not None:
                    break
            # Like run_shell: once the command ends, children it left behind go too. Output
            # already in the pipe stays readable, so the drain below still collects it.
            kill_command(job.proc)
            for task in (copy, exited):
                try:
                    await asyncio.wait_for(asyncio.shield(task), _DRAIN_SECONDS)
                except asyncio.TimeoutError:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        finally:
            for task in (copy, exited):
                task.cancel()
            await asyncio.gather(copy, exited, return_exceptions=True)

    async def _copy(self, job):
        with open(job.path, "wb", buffering=0) as fh:
            while chunk := await job.proc.stdout.read(65536):
                fh.write(chunk)
                job.updated.set()

    async def _record(self, job):
        if job.detached and self.store is not None:
            try:
                await self.store.append_activity(
                    self.role, "tool_use", f"$ {job.command} [{job.id} {job.status}]",
                    _file_text(job.path)[:50_000], node_id=self.node_id)
            except OwnershipLost:
                # A CancelledError subclass: without this the pump would end as "cancelled".
                log.warning("[%s] finished after its task owner was released; not recorded", job.id)
            except Exception:  # noqa: BLE001
                log.exception("[%s] could not record the finished job", job.id)

    def text(self, job: Job) -> str:
        return _file_text(job.path)

    def read(self, job: Job, cursor: int = 0, limit: int = _READ_CAP) -> tuple[str, int, bool]:
        """Text written after byte offset `cursor` → (text, next cursor, more waiting)."""
        try:
            with open(job.path, "rb") as fh:
                size = fh.seek(0, os.SEEK_END)
                # A cursor past the end would skip what is written up to it once the file grows.
                cursor = min(max(0, int(cursor)), size)
                fh.seek(cursor)
                data = fh.read(4 * limit + 8)
        except OSError:
            cursor = max(0, int(cursor))
            return "", cursor, False
        # A running job can end mid multi-byte character: leave those bytes for the next read.
        decode = codecs.getincrementaldecoder("utf-8")(errors="replace")
        text = decode.decode(data, final=job.done.is_set())
        if len(text) > limit:
            used, text = _char_boundary(data, limit), text[:limit]
        else:
            used = len(data) - len(decode.getstate()[0])
        return text, cursor + used, used > 0 and cursor + used < size

    async def read_when_new(self, job: Job, cursor: int, wait: float) -> tuple[str, int, bool]:
        """read(), blocking until new output, the job's end, or `wait` seconds pass."""
        deadline = time.monotonic() + max(0.0, wait)
        while True:
            job.updated.clear()  # before reading, so a write between the read and the wait still wakes us
            result = self.read(job, cursor)
            if job.done.is_set():
                return result
            if not result[0]:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return result
                try:
                    await asyncio.wait_for(job.updated.wait(), remaining)
                except asyncio.TimeoutError:
                    return self.read(job, cursor)
                continue
            # The last output usually precedes the exit by milliseconds: report them together,
            # unless more output is already waiting or the caller asked not to wait.
            remaining = deadline - time.monotonic()
            if result[2] or remaining <= 0:
                return result
            try:
                await asyncio.wait_for(job.done.wait(), min(_EXIT_GRACE, remaining))
            except asyncio.TimeoutError:
                return result
            return self.read(job, cursor)

    def kill(self, job: Job, reason: str = "") -> None:
        # A command that already exited on its own is not "killed" while its pump finishes.
        if job.status == "running" and job.proc.returncode is None:
            job.stop_requested, job.note = True, reason or job.note
            kill_command(job.proc)

    async def stop(self, job: Job, reason: str = "") -> None:
        self.kill(job, reason)
        try:
            await asyncio.wait_for(asyncio.shield(job.done.wait()), _DRAIN_SECONDS * 2)
        except asyncio.TimeoutError:
            pass

    def release(self, job: Job) -> str:
        """A finished foreground job: its output was returned; nobody reads it again."""
        self.jobs.pop(job.id, None)
        text = _file_text(job.path)
        try:
            os.remove(job.path)
        except OSError:
            pass
        return text

    def close(self) -> int:
        running = 0
        for job in list(self.jobs.values()):
            if job.status == "running":
                running += 1
            self.kill(job, "stopped: the intent that started it has ended")
            if job.task is not None:
                _closing.add(job.task)
                job.task.add_done_callback(_closing.discard)
        self.jobs.clear()
        return running
