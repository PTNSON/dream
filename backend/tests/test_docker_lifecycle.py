"""Provider-free HTTP lifecycle verification; all writes stay in a temporary schema."""
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
import unittest

from test_application_api import HttpLifecycleTests


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set dedicated DREAM_TEST_PG_DSN')
class DockerLifecycleTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = HttpLifecycleTests.asyncSetUp
    start = HttpLifecycleTests.start
    cleanup = HttpLifecycleTests.cleanup
    until = HttpLifecycleTests.until
    post = HttpLifecycleTests.post
    deadline_seconds = '0'
    heartbeat_seconds = '30'

    async def asyncTearDown(self):
        # Keep startup/traceback logs even when a lifecycle assertion fails.
        for index in range(len(getattr(self, 'processes', []))):
            log = Path(self.temp.name) / f'api-{index}.log'
            if log.exists():
                self.export(f'api-{index}.log', log.read_text(errors='replace'))

    async def read(self, path):
        response = await self.client.get(path)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def export(self, filename, body):
        directory = os.environ.get('DREAM_VERIFICATION_OUT')
        if directory:
            target = Path(directory)
            target.mkdir(parents=True, exist_ok=True)
            (target / filename).write_text(body, encoding='utf-8')

    async def test_pause_resume_recordings_survive_backend_restart(self):
        seconds = float(os.environ.get('DREAM_SMOKE_ACTIVE_SECONDS', '0'))
        self.assertTrue(0 <= seconds <= 3600, 'smoke duration must be 0..3600 seconds')
        created = await self.post('/api/tasks', {
            'goal': 'Local Docker verification: preserve observation across Pause, restart and Resume.',
            'start': True, 'workers': 1,
        })
        tid = created['id']
        findings = await self.until(f'/api/tasks/{tid}/nodes?kind=finding', lambda p: bool(p['nodes']))
        intents = await self.read(f'/api/tasks/{tid}/nodes?kind=intent')
        iid = intents['nodes'][0]['id']
        history_path = f'/api/tasks/{tid}/agent-history?agent=worker&node_id={iid}'
        initial = await self.until(history_path, lambda p: any(e['kind'] == 'model_response' for e in p['events']))
        original_events = {e['id'] for e in initial['events']}
        self.assertTrue(initial['summary']['usage']['measured_calls'])
        started = time.monotonic()
        while True:
            execution = await self.read(f'/api/tasks/{tid}/execution')
            self.assertEqual((execution['status'], execution['execution_state']), ('open', 'running'))
            self.assertIsNone(execution['deadline_at'])
            health = await self.read('/api/health')
            self.assertTrue(health['ok'])
            self.assertEqual(health['services']['tasks'], 'running')
            elapsed = time.monotonic() - started
            if elapsed >= seconds:
                break
            print(f'Local verification: task running {elapsed:.0f}/{seconds:.0f}s; no provider calls.', flush=True)
            await asyncio.sleep(min(30, seconds - elapsed))

        await self.post(f'/api/tasks/{tid}/pause', {'reason': 'Verify durable checkpoint and recordings.'})
        await self.until(f'/api/tasks/{tid}/execution', lambda p: p['execution_state'] == 'paused')
        paused = await self.read(history_path)
        self.assertTrue(original_events.issubset({e['id'] for e in paused['events']}))
        sessions = (await self.read(f'/api/tasks/{tid}/sessions?agent=worker'))['sessions']
        self.assertEqual(sessions[0]['state'], 'interrupted')
        checkpoints = await self.admin.fetchval(
            f'SELECT count(*) FROM "{self.schema}".agent_checkpoints WHERE exploration_id=$1', int(tid))
        self.assertGreater(checkpoints, 0)
        artifact = await self.client.get(f'/api/tasks/{tid}/artifacts/proof.txt')
        self.assertEqual(artifact.text, 'local fixture artifact')

        # Restart the actual HTTP server while paused; a restart must not launch work.
        self.processes[-1].terminate()
        await asyncio.wait_for(self.processes[-1].wait(), 20)
        await self.start()
        restored = await self.read(f'/api/tasks/{tid}/execution')
        self.assertEqual((restored['status'], restored['execution_state']), ('open', 'paused'))
        preserved = await self.read(history_path)
        self.assertEqual({e['id'] for e in paused['events']}, {e['id'] for e in preserved['events']})
        await self.post(f'/api/tasks/{tid}/resume')
        await self.until(f'/api/tasks/{tid}/execution', lambda p: p['status'] == 'achieved')
        self.export('post-resume-history.json', json.dumps(await self.read(history_path), indent=2))
        completed = await self.until(history_path, lambda p: p['summary']['state'] == 'done')
        resumed_sessions = (await self.read(f'/api/tasks/{tid}/sessions?agent=worker'))['sessions']
        self.assertEqual(resumed_sessions[-1]['state'], 'completed')
        self.assertTrue(resumed_sessions[-1]['log_complete'])
        self.assertGreaterEqual(completed['summary']['runs'], 2)
        self.assertGreaterEqual(completed['summary']['usage']['measured_calls'], 2)
        self.assertTrue(original_events.issubset({e['id'] for e in completed['events']}))
        self.assertEqual(len((await self.read(f'/api/tasks/{tid}/nodes?kind=goal'))['nodes']), 1)
        self.assertEqual(len((await self.read(f'/api/tasks/{tid}/nodes?kind=fact'))['nodes']), 1)
        summary = await self.read(f'/api/tasks/{tid}/summary')
        self.assertGreaterEqual(summary['usage']['measured_calls'], 2)
        download = await self.client.get(f'/api/tasks/{tid}/agent-history.jsonl')
        self.assertEqual(download.status_code, 200)
        self.export('task-history.jsonl', download.text)

        # Deliberate local model failure must remain diagnosable after Stop.
        failed = await self.post('/api/tasks', {
            'goal': 'RECORD_ERROR_FIXTURE: record an intentional local model error.',
            'start': True, 'workers': 1,
        })
        failed_id = failed['id']
        errors = await self.until(f'/api/tasks/{failed_id}/history',
                                  lambda p: any(e['kind'] == 'model_error' for e in p['events']))
        self.assertIn('scripted local model failure', json.dumps(errors))
        await self.post(f'/api/tasks/{failed_id}/stop', {'reason': 'End intentional error verification.'})
        await self.until(f'/api/tasks/{failed_id}/execution', lambda p: p['execution_state'] == 'stopped')
        download = await self.client.get(f'/api/tasks/{failed_id}/agent-history.jsonl')
        self.assertEqual(download.status_code, 200)
        self.export('failure-history.jsonl', download.text)
        for index in range(len(self.processes)):
            log = Path(self.temp.name) / f'api-{index}.log'
            self.export(f'api-{index}.log', log.read_text(errors='replace'))
        self.export('lifecycle.json', json.dumps({
            'verified_at': datetime.now(timezone.utc).isoformat(),
            'provider_calls': 0, 'usage_is_synthetic': True,
            'database_isolation': 'separate PostgreSQL test service; temporary schema removed after verification',
            'active_seconds': round(elapsed, 2),
            'transitions': ['running', 'paused', 'backend restarted', 'paused', 'resumed', 'achieved'],
            'checkpoint_rows_before_resume': checkpoints,
            'worker_runs': completed['summary']['runs'],
            'recorded_usage': summary['usage'],
            'findings_preserved': len(findings['nodes']),
            'error_recorded': 'scripted local model failure',
        }, indent=2))


if __name__ == '__main__':
    unittest.main(verbosity=2)
