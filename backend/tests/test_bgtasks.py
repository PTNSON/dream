"""Background jobs and the Bash/TaskOutput/TaskStop tools, over real subprocesses."""
import asyncio
import os
from dataclasses import replace
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from dream import bgtasks
from dream.bgtasks import book_for, close_dir
from dream.config import CONFIG
from dream.tools import shell as shell_module
from dream.tools.shell import make_shell_tools


def command(*args):
    return subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)


def script(code):
    return command(sys.executable, "-c", code)


class JobBookTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workdir = str(Path(self.tmp.name) / "work")
        self.book = book_for(self.workdir)
        self.addCleanup(close_dir, self.workdir)

    async def start(self, code):
        return await self.book.start(script(code), self.workdir, None)

    async def test_finished_job_holds_output_and_exit_code(self):
        job = await self.start("print('hello', flush=True); raise SystemExit(3)")
        await asyncio.wait_for(job.done.wait(), 20)
        self.assertEqual((job.status, job.exit_code), ("exited", 3))
        self.assertEqual(self.book.release(job), "hello\n")
        self.assertFalse(os.path.exists(job.path))
        self.assertIsNone(self.book.get(job.id))

    async def test_unawaited_job_keeps_running_and_reads_incrementally(self):
        job = await self.start("import time; print('first', flush=True); time.sleep(3); print('second', flush=True)")
        first, cursor, _ = await self.book.read_when_new(job, 0, 10)
        self.assertEqual(first, "first\n")
        self.assertEqual(job.status, "running")
        started = asyncio.get_running_loop().time()
        self.assertEqual(await self.book.read_when_new(job, cursor, 0.3), ("", cursor, False))
        self.assertLess(asyncio.get_running_loop().time() - started, 2.5)
        second, cursor, more = await self.book.read_when_new(job, cursor, 10)
        self.assertEqual(second, "second\n")
        self.assertEqual(job.status, "exited")
        self.assertEqual(self.book.read(job, cursor), ("", cursor, False))

    async def test_long_output_is_paged_by_cursor(self):
        job = await self.start("print('0123456789abcdefghij', end='', flush=True)")
        await asyncio.wait_for(job.done.wait(), 20)
        text, cursor, more = self.book.read(job, 0, 10)
        self.assertEqual((text, cursor, more), ("0123456789", 10, True))
        self.assertEqual(self.book.read(job, cursor, 10), ("abcdefghij", 20, False))

    async def test_stop_kills_a_running_job(self):
        job = await self.start("import time; print('early', flush=True); time.sleep(60)")
        await self.book.read_when_new(job, 0, 10)
        await self.book.stop(job, "stopped by test")
        self.assertEqual((job.status, job.note), ("killed", "stopped by test"))
        self.assertIsNotNone(job.exit_code)
        self.assertEqual(self.book.read(job)[0], "early\n")

    async def test_hard_cap_kills_a_job_that_never_ends(self):
        with patch.object(bgtasks, "CONFIG", replace(CONFIG, bg_timeout=0.5)):
            job = await self.start("import time; time.sleep(60)")
            await asyncio.wait_for(job.done.wait(), 20)
        self.assertEqual(job.status, "killed")
        self.assertIn("hard cap", job.note)

    async def test_cursor_past_the_end_is_clamped(self):
        job = await self.start("print('abc', end='', flush=True)")
        await asyncio.wait_for(job.done.wait(), 20)
        self.assertEqual(self.book.read(job, 99), ("", 3, False))

    async def test_kill_after_the_command_exited_keeps_it_exited(self):
        job = await self.start("raise SystemExit(0)")
        await job.proc.wait()
        self.book.kill(job, "too late")
        await asyncio.wait_for(job.done.wait(), 20)
        self.assertEqual((job.status, job.exit_code, job.note), ("exited", 0, ""))

    async def test_a_later_owner_records_jobs_under_its_store_and_role(self):
        store = AsyncMock()
        self.assertIs(book_for(self.workdir, store, 9, "retester"), self.book)
        job = await self.start("print('r', flush=True)")
        job.detached = True
        await asyncio.wait_for(job.task, 20)
        store.append_activity.assert_awaited_once()
        self.assertEqual(store.append_activity.await_args.args[0], "retester")
        self.assertEqual(store.append_activity.await_args.kwargs["node_id"], 9)

    async def test_paging_after_an_invalid_byte_keeps_the_next_character(self):
        job = await self.start("import sys; sys.stdout.buffer.write(b'\\xc3abc'); sys.stdout.flush()")
        await asyncio.wait_for(job.done.wait(), 20)
        self.assertEqual(self.book.read(job, 0, 1), ("�", 1, True))
        self.assertEqual(self.book.read(job, 1, 10), ("abc", 4, False))

    async def test_zero_wait_returns_new_output_without_the_exit_grace(self):
        job = await self.start("import time; print('x', flush=True); time.sleep(60)")
        await self.book.read_when_new(job, 0, 10)
        started = asyncio.get_running_loop().time()
        self.assertEqual(await self.book.read_when_new(job, 0, 0), ("x\n", 2, False))
        self.assertLess(asyncio.get_running_loop().time() - started, 0.5)

    async def test_job_keeps_running_after_it_closes_its_output(self):
        # `tool -o out.txt > /dev/null 2>&1`: the pipe hits EOF long before the command ends.
        code = ("import os, time; os.close(1); os.close(2); time.sleep(1); "
                "open('marker', 'w').write('done')")
        prefix = "" if os.name == "nt" else "exec "  # The shell itself must not hold the pipe.
        job = await self.book.start(prefix + script(code), self.workdir, None)
        await asyncio.wait_for(job.done.wait(), 20)
        self.assertEqual((job.status, job.exit_code), ("exited", 0))
        self.assertTrue(os.path.exists(os.path.join(self.workdir, "marker")))

    async def test_record_after_the_owner_is_released_is_logged_not_cancelled(self):
        from dream.recovery import OwnershipLost
        store = AsyncMock()
        store.append_activity.side_effect = OwnershipLost("task owner is no longer active")
        book = bgtasks.JobBook(self.workdir, store, 7)
        job = await book.start(script("print('x', flush=True)"), self.workdir, None)
        job.detached = True
        with self.assertLogs("dream.bgtasks", "WARNING") as logs:
            await asyncio.wait_for(asyncio.gather(job.task, return_exceptions=True), 20)
        self.assertFalse(job.task.cancelled())
        self.assertIn("not recorded", logs.output[0])

    async def test_close_and_wait_lets_stopped_jobs_record_themselves(self):
        workdir = str(Path(self.tmp.name) / "owned")
        store = AsyncMock()
        book = book_for(workdir, store, 7)
        job = await book.start(script("import time; print('partial', flush=True); time.sleep(60)"),
                               workdir, None)
        job.detached = True
        await book.read_when_new(job, 0, 10)
        self.assertEqual(await bgtasks.close_dir_and_wait(workdir), 1)
        self.assertTrue(job.done.is_set())
        store.append_activity.assert_awaited_once()
        summary, output = store.append_activity.await_args.args[2:4]
        self.assertIn("killed", summary)
        self.assertIn("partial", output)

    async def test_closing_the_directory_stops_its_jobs(self):
        job = await self.start("import time; time.sleep(60)")
        self.assertEqual(close_dir(self.workdir), 1)
        await asyncio.wait_for(job.done.wait(), 20)
        self.assertEqual(job.status, "killed")
        self.assertIsNot(book_for(self.workdir), self.book)


class ShellToolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workdir = str(Path(self.tmp.name) / "work")
        self.addCleanup(close_dir, self.workdir)

    def tools(self, intent_id=7, **config):
        guard = patch("dream.tools.shell.get_guard")
        guard.start().return_value.authorize = AsyncMock(return_value=(True, ""))
        self.addCleanup(guard.stop)
        cfg = patch.object(shell_module, "CONFIG", replace(CONFIG, browser_enabled=False, **config))
        cfg.start()
        self.addCleanup(cfg.stop)
        return {t.name: t for t in make_shell_tools(None, intent_id, self.workdir)}

    async def test_normal_command_returns_output_and_leaves_no_job(self):
        result = await self.tools()["Bash"].ainvoke({"command": script("print('plain', flush=True)")})
        self.assertEqual((result["exit_code"], result["timed_out"], result["output"]), (0, False, "plain\n"))
        self.assertEqual(await self.tools()["TaskOutput"].ainvoke({}), {"tasks": []})

    async def test_timed_out_command_keeps_running_in_the_background(self):
        tools = self.tools(command_timeout=0.7)
        result = await tools["Bash"].ainvoke({"command": script(
            "import time; print('early', flush=True); time.sleep(60)")})
        self.assertTrue(result["timed_out"])
        self.assertIsNone(result["exit_code"])
        self.assertIn("early", result["output"])
        self.assertFalse(result["has_more"])
        self.assertTrue(os.path.exists(os.path.join(self.workdir, result["output_file"])))
        followed = await tools["TaskOutput"].ainvoke(
            {"task_id": result["task_id"], "cursor": result["cursor"], "wait_seconds": 0.2})
        self.assertEqual(followed["status"], "running")
        stopped = await tools["TaskStop"].ainvoke({"task_id": result["task_id"]})
        self.assertEqual(stopped["status"], "killed")
        self.assertIn("early", stopped["output"])
        self.assertEqual(stopped["output_file"], result["output_file"])
        tail = await tools["TaskStop"].ainvoke({"task_id": result["task_id"], "cursor": result["cursor"]})
        self.assertEqual((tail["output"], tail["cursor"]), ("", result["cursor"]))

    async def test_run_in_background_returns_at_once_and_reports_completion(self):
        tools = self.tools()
        started = await tools["Bash"].ainvoke(
            {"command": script("import time; time.sleep(0.5); print('bg done', flush=True)"),
             "run_in_background": True})
        self.assertEqual(started["status"], "running")
        listed = await tools["TaskOutput"].ainvoke({})
        self.assertEqual([t["task_id"] for t in listed["tasks"]], [started["task_id"]])
        done = await tools["TaskOutput"].ainvoke({"task_id": started["task_id"], "wait_seconds": 20})
        self.assertEqual((done["status"], done["exit_code"], done["output"]), ("exited", 0, "bg done\n"))

    async def test_timed_out_command_without_an_owning_intent_is_still_killed(self):
        tools = self.tools(intent_id=None, command_timeout=0.7)
        result = await tools["Bash"].ainvoke({"command": script("import time; time.sleep(60)")})
        self.assertTrue(result["timed_out"])
        self.assertNotIn("task_id", result)
        self.assertIsNotNone(result["exit_code"])
        self.assertEqual((await self.tools()["TaskOutput"].ainvoke({}))["tasks"], [])

    async def test_cancelled_command_is_stopped_and_cleaned_up(self):
        tools = self.tools()
        book = book_for(self.workdir)
        run = asyncio.create_task(tools["Bash"].ainvoke(
            {"command": script("import time; print('early', flush=True); time.sleep(60)")}))
        for _ in range(200):
            if book.jobs:
                break
            await asyncio.sleep(0.05)
        job = next(iter(book.jobs.values()))
        await book.read_when_new(job, 0, 10)
        run.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await run
        self.assertTrue(job.done.is_set())
        self.assertEqual(job.status, "killed")
        self.assertEqual(book.jobs, {})
        self.assertFalse(os.path.exists(job.path))

    async def test_sleep_rejects_nan_and_clamps_its_range(self):
        sleep = self.tools()["sleep"]
        self.assertIn("error", await sleep.ainvoke({"seconds": float("nan")}))
        self.assertEqual(await sleep.ainvoke({"seconds": -5}), "slept 0.0s")

    async def test_run_in_background_needs_an_owning_intent(self):
        result = await self.tools(intent_id=None)["Bash"].ainvoke(
            {"command": "must not run", "run_in_background": True})
        self.assertIn("owning intent", result["error"])


if __name__ == "__main__":
    unittest.main()
