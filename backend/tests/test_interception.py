"""Interception through the real RuntimeAgent tool node and authenticated API."""
import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from dream.agent_runtime import RuntimeAgent
from dream.execution import RunControl, execution_scope
from dream.overview import OverviewReads
import test_registry as registry_fixture
from test_reporter import ScriptedChatModel


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'dedicated PostgreSQL required')
class InterceptionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await registry_fixture.RegistryPostgresTests.asyncSetUp(self)
        from api.main import app
        app.state.pool = self.pool
        self.stack.enter_context(patch.dict(os.environ, {'DREAM_API_TOKEN': 'interception-test'}))
        self.client = await self.stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://fixture',
        ))
        self.calls = []

        @tool
        async def fixture_write(value: str) -> str:
            """Record an inert value in memory."""
            self.calls.append(value)
            return 'executed'

        self.tool = fixture_write
        self.config = {
            'enabled': True, 'role': 'worker', 'profile': None, 'tools': [self.tool.name],
            'mcp': [], 'prompt': 'Fixture', 'run_seconds': 15, 'max_turns': 0,
        }

    def authenticate(self):
        self.client.headers['Authorization'] = 'Bearer interception-test'

    async def create_rule(self, **overrides):
        response = await self.client.post('/api/intercept/rules', json={
            'name': 'Test rule', 'pattern': 'fixture_write', **overrides,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    async def invoke(self, value='sample'):
        model = ScriptedChatModel(responses=[
            AIMessage(content='', tool_calls=[{
                'name': self.tool.name, 'args': {'value': value}, 'id': 'test-call',
            }]),
            AIMessage(content='done'),
        ])
        agent = RuntimeAgent(self.store, 'worker', 'Fixture', [self.tool], lambda: model, {})
        with patch.object(agent, 'settings', AsyncMock(return_value=self.config)):
            state = await agent.ainvoke({'messages': [HumanMessage(content='Call the fixture')]})
        return next(message for message in state['messages'] if isinstance(message, ToolMessage))

    async def approvals(self):
        response = await self.client.get('/api/intercept/approvals')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def wait_pending(self):
        async with asyncio.timeout(5):
            while True:
                pending = [row for row in await self.approvals() if row['status'] == 'pending']
                if pending:
                    return pending[0]
                await asyncio.sleep(0.03)

    async def test_crud_priority_regex_and_live_rule_changes(self):
        self.assertEqual((await self.client.get('/api/intercept/rules')).status_code, 401)
        self.assertEqual((await self.client.get('/api/intercept/approvals')).status_code, 401)
        self.authenticate()
        invalid = await self.client.post('/api/intercept/rules', json={
            'name': 'Invalid', 'pattern': '(', 'match_type': 'regex',
        })
        self.assertEqual(invalid.status_code, 422)
        self.assertIn('Invalid RE2 pattern', invalid.text)
        lower = await self.create_rule(action='allow', priority=5)
        higher = await self.create_rule(
            action='deny', priority=10, match_target='tool_input', match_type='regex',
            pattern='"value":"(restricted|blocked)"', message='Fixture denied',
        )
        path = f"/api/intercept/rules/{higher['id']}"
        rules = (await self.client.get('/api/intercept/rules')).json()
        self.assertEqual([row['id'] for row in rules], [higher['id'], lower['id']])
        self.assertEqual((await self.invoke('restricted')).content, '[blocked] Fixture denied')
        self.assertEqual(self.calls, [])
        self.assertEqual((await self.invoke('Restricted')).content, 'executed')
        enabled = await self.client.patch(path, json={'enabled': False})
        self.assertFalse(enabled.json()['enabled'])
        self.assertEqual((await self.invoke('restricted')).content, 'executed')
        changed = {key: value for key, value in higher.items() if key != 'id'}
        updated = await self.client.put(path, json={**changed, 'priority': 5})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual((await self.invoke('restricted')).content, 'executed')
        self.assertEqual((await self.client.delete(path)).status_code, 200)
        self.assertEqual((await self.client.delete(path)).status_code, 404)
        records = await self.approvals()
        self.assertEqual([row['status'] for row in records], ['allowed', 'allowed', 'allowed', 'denied'])
        self.assertIsNone(records[-1]['rule_id'])
        self.assertEqual(records[-1]['rule_name'], higher['name'])

    async def test_ask_waits_for_one_operator_decision_and_never_bypasses_run_control(self):
        self.authenticate()
        await self.create_rule(action='ask', timeout_enabled=False)
        for action in ('deny', 'allow'):
            run = asyncio.create_task(self.invoke(action))
            try:
                record = await self.wait_pending()
                self.assertFalse(run.done())
                self.assertEqual(self.calls, [])
                self.assertEqual((await OverviewReads(self.pool).snapshot())['system']['pending_approvals'], 1)
                path = f"/api/intercept/approvals/{record['id']}"
                detail = await self.client.get(path)
                self.assertEqual(json.loads(detail.json()['tool_input']), {'value': action})
                decisions = await asyncio.gather(*(
                    self.client.post(path + '/decide', json={'action': action}) for _ in range(2)
                ))
                self.assertEqual(sorted(response.status_code for response in decisions), [200, 409])
                result = await asyncio.wait_for(run, 5)
                self.assertEqual(result.status, 'success' if action == 'allow' else 'error')
            finally:
                if not run.done():
                    run.cancel()
                    await asyncio.gather(run, return_exceptions=True)
        self.assertEqual(self.calls, ['allow'])
        with execution_scope(RunControl(stopped=True)):
            result = await self.invoke()
        self.assertIn('run has stopped', result.content)
        self.assertEqual(len(await self.approvals()), 2)

    async def test_timeout_cancellation_and_abandoned_waits(self):
        self.authenticate()
        rule = await self.create_rule(action='ask', timeout_seconds=1)
        self.assertEqual((await self.invoke()).status, 'error')
        self.assertEqual((await self.approvals())[0]['status'], 'timeout')
        path = f"/api/intercept/rules/{rule['id']}"
        changed = {key: value for key, value in rule.items() if key != 'id'}
        response = await self.client.put(path, json={**changed, 'timeout_action': 'allow'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((await self.invoke('timed approval')).content, 'executed')
        self.assertEqual((await self.approvals())[0]['effective_action'], 'allow')

        run = asyncio.create_task(self.invoke())
        try:
            pending = await self.wait_pending()
            run.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await run
            self.assertEqual((await self.approvals())[0]['status'], 'cancelled')
        finally:
            if not run.done():
                run.cancel()
                await asyncio.gather(run, return_exceptions=True)

        async with self.pool.acquire() as con:
            await con.execute("""
                UPDATE intercept_approvals SET status='pending', live_until=now()-interval '1 second'
                WHERE id=$1
            """, int(pending['id']))
        response = await self.client.post(
            f"/api/intercept/approvals/{pending['id']}/decide", json={'action': 'allow'},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual((await self.approvals())[0]['status'], 'cancelled')
        self.assertEqual(self.calls, ['timed approval'])

    async def test_tool_scope_and_history_detail(self):
        self.authenticate()
        await self.create_rule(action='allow')
        base = '/api/intercept'
        scope = await self.client.get(base + '/scope')
        self.assertIsNone(scope.json()['tools'])
        self.assertIn('http_request', scope.json()['available'])
        response = await self.client.put(base + '/scope', json={'tools': []})
        self.assertEqual(response.json()['tools'], [])
        await self.invoke('excluded')
        self.assertEqual(await self.approvals(), [])

        await self.client.put(base + '/scope', json={'tools': [self.tool.name]})
        await self.invoke('included')
        self.assertEqual(self.calls, ['excluded', 'included'])
        response = await self.client.get(base + '/approvals/history', params={'status':'allowed','q':'fixture_write'})
        self.assertEqual(response.status_code, 200, response.text)
        record = response.json()['items'][0]
        detail = (await self.client.get(base + '/approvals/' + record['id'])).json()
        self.assertEqual(detail['rule_snapshot']['pattern'], 'fixture_write')
        self.assertEqual(detail['tool_result_status'], 'success')
        self.assertEqual(detail['tool_result'], 'executed')
        self.assertEqual((await self.client.get(base + '/approvals/pending')).json(), [])

    async def test_asset_blocks_and_notification_delivery(self):
        self.authenticate()
        path = '/api/asset-blocks'
        invalid = await self.client.post(path, json={'kind':'cidr','pattern':'bad'})
        self.assertEqual(invalid.status_code, 422)
        response = await self.client.post(path, json={
            'kind':'exact_domain','pattern':'BLOCKED.example.','note':'Asset policy fixture',
        })
        self.assertEqual(response.status_code, 201, response.text)
        rule = response.json()
        self.assertEqual(rule['pattern'], 'blocked.example')
        with self.assertRaisesRegex(ValueError, 'Asset policy fixture'):
            await self.store.insert_asset('endpoint', {'url':'https://blocked.example/path'}, owner_node=None)
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval('SELECT count(*) FROM assets'), 0)
        await self.client.patch(path + '/' + rule['id'], json={'enabled':False})
        self.assertGreater(await self.store.insert_asset(
            'endpoint', {'url':'https://blocked.example/path'}, owner_node=None,
        ), 0)
        self.assertEqual((await self.client.delete(path + '/' + rule['id'])).status_code, 200)

        async def create_finding(title):
            async with self.pool.acquire() as con:
                await con.execute("""
                    INSERT INTO exploration_nodes(exploration_id,kind,state,payload)
                    VALUES($1,'finding','confirmed',$2)
                """, self.store.exp_id, {'title':title,'severity':'info'})

        await create_finding('Delivered fixture')
        self.assertEqual((await self.client.get('/api/notifications/settings')).json()['total'], 1)
        await self.client.put('/api/notifications/settings', json={'enabled':False})
        await create_finding('While paused')
        records = (await self.client.get('/api/notifications/deliveries', params={'event':'finding.created'})).json()
        self.assertEqual([row['data']['title'] for row in records['items']], ['Delivered fixture'])
