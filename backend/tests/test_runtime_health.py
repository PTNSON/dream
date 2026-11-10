import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
import httpx
from api.main import health


class RuntimeHealthTests(unittest.IsolatedAsyncioTestCase):
    async def probe(self, *, database_error=False, stopped=False):
        async def query(_):
            if database_error:
                raise ConnectionError('fixture database offline')
            return 1

        @asynccontextmanager
        async def acquire():
            yield SimpleNamespace(fetchval=query)

        runner = asyncio.get_running_loop().create_future()
        if stopped:
            runner.set_result(None)
        app = FastAPI()
        app.state.pool = SimpleNamespace(acquire=acquire)
        app.state.chat_service_status = {'state': 'running'}
        app.state.background_services = {'tasks': runner, 'operations': None, 'registry': None}
        app.add_api_route('/api/health', health)
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://fixture') as client:
                return await client.get('/api/health')
        finally:
            runner.cancel()

    async def test_database_and_admission_service_are_healthy(self):
        response = await self.probe()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['services']['database'], 'ready')
        self.assertEqual(response.json()['services']['tasks'], 'running')

    async def test_stopped_admission_service_is_not_a_healthy_ui(self):
        response = await self.probe(stopped=True)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['services']['tasks'], 'stopped')

    async def test_database_outage_is_reported_without_exposing_connection_details(self):
        response = await self.probe(database_error=True)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['services']['database'], 'unavailable')
        self.assertNotIn('fixture database offline', response.text)

    async def test_pause_and_stop_are_named_before_cancelling_execution(self):
        from dream.task_process import _watch_control
        for action in ('pause', 'stop'):
            connection = SimpleNamespace(fetchrow=AsyncMock(return_value={
                'token': 'fixture', 'state': 'running', 'control_action': action,
            }))
            execution = Mock()
            execution.cancelling.return_value = 0
            execution.done.return_value = True
            reasons = []
            await _watch_control(connection, 1, 'fixture', execution, None, 0, on_interrupt=reasons.append)
            self.assertEqual(reasons, [f'Task {action} requested by user.'])
            execution.cancel.assert_called_once_with(reasons[0])
