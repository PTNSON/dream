"""Real subprocess-tree tests, runnable with only Python's standard library."""
import asyncio
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from dream.processes import run_shell


class CommandProcessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "child.py").write_text(
            "import pathlib,sys,time\n"
            "p=pathlib.Path(sys.argv[1])\n"
            "while True:\n"
            " p.write_text(str(time.monotonic()))\n"
            " time.sleep(0.04)\n", encoding="utf-8")
        (self.root / "parent.py").write_text(
            "import pathlib,subprocess,sys,time\n"
            "p=pathlib.Path(sys.argv[1])\n"
            "subprocess.Popen([sys.executable,str(p/'child.py'),str(p/'beat')],"
            "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
            "while not (p/'beat').exists():time.sleep(0.01)\n"
            "print('child started',flush=True)\n"
            "if sys.argv[2]=='wait':time.sleep(60)\n", encoding="utf-8")

    def command(self, *args):
        return subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)

    def parent_command(self, mode="wait"):
        return self.command(sys.executable, str(self.root / "parent.py"), str(self.root), mode)

    async def ready(self):
        async with asyncio.timeout(8):
            while not (self.root / "beat").exists():
                await asyncio.sleep(0.02)

    async def assert_child_stopped(self):
        await asyncio.sleep(0.15)
        before = (self.root / "beat").read_bytes()
        await asyncio.sleep(0.2)
        self.assertEqual((self.root / "beat").read_bytes(), before, "child still running after parent stopped")

    async def test_normal_output_and_exit_code(self):
        cmd = self.command(sys.executable, "-c", "print('recorded output',flush=True);raise SystemExit(3)")
        rc, out, timed_out = await run_shell(cmd, self.tmp.name, None, 8)
        self.assertEqual(rc, 3)
        self.assertIn(b"recorded output", out)
        self.assertFalse(timed_out)

    async def test_timeout_kills_child_and_keeps_already_printed_output(self):
        rc, out, timed_out = await run_shell(self.parent_command(), self.tmp.name, None, 2)
        self.assertTrue(timed_out)
        self.assertIn(b"child started", out)
        await self.assert_child_stopped()

    async def test_cancellation_waits_for_child_cleanup(self):
        task = asyncio.create_task(run_shell(self.parent_command(), self.tmp.name, None, 30))
        try:
            await self.ready()
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 8)
        await self.assert_child_stopped()

    async def test_background_child_is_removed_even_if_shell_exits_normally(self):
        rc, out, timed_out = await run_shell(self.parent_command("exit"), self.tmp.name, None, 8)
        self.assertFalse(timed_out)
        self.assertEqual(rc, 0, out.decode(errors="replace"))
        self.assertIn(b"child started", out)
        await self.assert_child_stopped()

    async def test_cancellation_during_spawn_does_not_lose_the_process(self):
        name = "create_subprocess_exec" if os.name == "nt" else "create_subprocess_shell"
        original = getattr(asyncio, name)
        release = asyncio.Event()

        async def delayed_spawn(*args, **kwargs):
            proc = await original(*args, **kwargs)
            await release.wait()
            return proc

        with patch.object(asyncio, name, side_effect=delayed_spawn):
            task = asyncio.create_task(run_shell(self.parent_command(), self.tmp.name, None, 30))
            try:
                await self.ready()
            finally:
                task.cancel()
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 8)
        await self.assert_child_stopped()


if __name__ == "__main__":
    unittest.main()
