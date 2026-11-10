import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.name != 'nt' and shutil.which('bash'), 'requires a POSIX shell')
class LauncherTests(unittest.TestCase):
    def launch(self, *args, wsl=False):
        script = Path(os.environ.get('DREAM_TEST_LAUNCHER', Path(__file__).resolve().parents[2] / 'runfrontend.sh'))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            trace = root / 'calls.jsonl'
            docker = root / 'docker'
            docker.write_text('#!/usr/bin/env python\nimport json,os,sys\n'
                              'with open(os.environ["LAUNCH_TRACE"],"a") as f: f.write(json.dumps(sys.argv[1:])+"\\n")\n')
            docker.chmod(0o755)
            env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ['PATH'],
                       LAUNCH_TRACE=str(trace), WSL_DISTRO_NAME='fixture' if wsl else '')
            result = subprocess.run(['bash', str(script), *args], env=env, capture_output=True, text=True, timeout=5)
            calls = [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
            return result, calls

    def test_start_does_not_force_a_rebuild(self):
        result, calls = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 1)
        self.assertNotIn('--build', calls[0])
        self.assertIn('--wait', calls[0])

    def test_update_explicitly_builds_and_stop_preserves_volumes(self):
        result, calls = self.launch('--build')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--build', calls[0])
        result, calls = self.launch('--stop')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [['compose', 'stop']])

    def test_unknown_action_does_not_start_any_service(self):
        result, calls = self.launch('--unknown')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(calls, [])

    def test_wsl_launcher_keeps_foreground_logs_attached(self):
        result, calls = self.launch(wsl=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[-1], ['compose', 'logs', '--follow', '--tail=20', 'api', 'web'])
