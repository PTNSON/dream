"""Explicit Compose verification command; no real provider or external target is used."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    if not os.environ.get('DREAM_TEST_PG_DSN'):
        raise SystemExit('DREAM_TEST_PG_DSN is required; use the Compose verify service.')
    os.environ.setdefault('DREAM_SMOKE_ACTIVE_SECONDS', '330')
    browser = '--browser' in sys.argv[1:]
    names = [
        'test_runtime_health.RuntimeHealthTests',
        'test_launchers.LauncherTests',
        'test_task_control.TaskControlTests.test_remote_pause_reaches_surviving_process_without_manager_handle',
        'test_task_control.TaskControlTests.test_actual_engine_pause_preserves_worker_checkpoint_and_frontier',
        'test_docker_lifecycle.DockerLifecycleTests',
    ]
    if browser:
        names = ['test_browser_runtime.BrowserSkillTests', 'test_browser_runtime.BrowserRuntimeTests']
    prefix = 'browser-' if browser else ''
    directory = Path(os.environ.get('DREAM_VERIFICATION_OUT', '/verification'))
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (prefix + 'result.json')).write_text(json.dumps({
        'state': 'running', 'passed': False,
        'started_at': datetime.now(timezone.utc).isoformat(), 'provider_calls': 0,
    }, indent=2), encoding='utf-8')
    class Tee:
        def __init__(self, file): self.file = file
        def write(self, value):
            sys.stderr.write(value)
            self.file.write(value)
        def flush(self):
            sys.stderr.flush()
            self.file.flush()
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    with (directory / (prefix + 'verification.log')).open('w', encoding='utf-8') as log:
        result = unittest.TextTestRunner(verbosity=2, stream=Tee(log)).run(suite)
    (directory / (prefix + 'result.json')).write_text(json.dumps({
        'verified_at': datetime.now(timezone.utc).isoformat(),
        'state': 'passed' if result.wasSuccessful() else 'failed',
        'passed': result.wasSuccessful(), 'tests_run': result.testsRun,
        'failures': len(result.failures), 'errors': len(result.errors),
        'skipped': len(result.skipped), 'provider_calls': 0,
    }, indent=2), encoding='utf-8')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
