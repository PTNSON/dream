"""Dashboard contracts against isolated PostgreSQL; no providers or target requests."""
import os
import unittest
import uuid
from unittest.mock import patch

import asyncpg
import httpx
from fastapi import FastAPI

from api.overview import router
from dream.overview import OverviewReads
from dream.storage.db import _SCHEMA, _init_connection
from dream.overview_usage import normalize_usage


class TokenNormalizationTests(unittest.TestCase):
    def test_normalized_cache_is_already_in_input(self):
        result = normalize_usage({'input_tokens': 100, 'output_tokens': 20, 'input_token_details': {'cache_read': 70}})
        self.assertEqual(result['input_tokens'], 100)
        self.assertEqual(result['cache_read_tokens'], 70)

    def test_openai_cached_prompt_is_not_added_twice(self):
        result = normalize_usage(provider={'prompt_tokens': 100, 'completion_tokens': 20, 'prompt_tokens_details': {'cached_tokens': 60}})
        self.assertEqual(result['input_tokens'], 100)
        self.assertEqual(result['cache_read_tokens'], 60)

    def test_raw_anthropic_cache_is_added_to_input(self):
        result = normalize_usage(raw={'input_tokens': 10, 'output_tokens': 20, 'cache_read_input_tokens': 70, 'cache_creation_input_tokens': 5})
        self.assertEqual(result['input_tokens'], 85)
        self.assertEqual(result['cache_write_tokens'], 5)

    def test_missing_and_invalid_usage_is_unknown(self):
        self.assertIsNone(normalize_usage())
        self.assertIsNone(normalize_usage({'input_tokens': -1, 'output_tokens': 2}))
        self.assertIsNone(normalize_usage({'input_tokens': True, 'output_tokens': 2}))


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set dedicated DREAM_TEST_PG_DSN')
class OverviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'dream_overview_test_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        await self.admin.execute(f'CREATE SCHEMA {self.schema}')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'], min_size=1, max_size=3,
            init=_init_connection, server_settings={'search_path': self.schema + ',public'})
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)

    async def asyncTearDown(self):
        await self.pool.close()
        await self.admin.execute(f'DROP SCHEMA {self.schema} CASCADE')
        await self.admin.close()

    async def test_empty_snapshot_has_real_zeroes_and_calendar_days(self):
        result = await OverviewReads(self.pool).snapshot(7)
        self.assertEqual(result['summary']['tasks_total'], 0)
        self.assertEqual(result['summary']['findings_total'], 0)
        self.assertEqual(result['summary']['exposures_total'], 0)
        self.assertEqual(len(result['trend']), 7)
        self.assertTrue(all(day['tasks'] == day['findings'] == 0 for day in result['trend']))
        self.assertEqual(result['recent_tasks'], [])
        self.assertEqual(result['timezone'], 'Asia/Ho_Chi_Minh')

    async def seed(self):
        async with self.pool.acquire() as con:
            big = 9007199254740993
            await con.execute("INSERT INTO explorations(id,goal) VALUES($1,'Large ID task')", big)
            running = await con.fetchval("INSERT INTO explorations(goal) VALUES('Running task') RETURNING id")
            hidden = await con.fetchval("INSERT INTO explorations(goal,conversation_only) VALUES('Private conversation',true) RETURNING id")
            await con.execute("INSERT INTO task_executions(exploration_id,state,mode,workers) VALUES($1,'running','bootstrap',2)", running)
            for task, state, severity in [(big,'confirmed','high'), (big,'confirmed','missing'), (big,'dismissed','critical'), (hidden,'confirmed','critical')]:
                await con.execute("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'finding',$2,$3)",
                    task, state, {'title': severity + ' finding', 'severity': severity})
            target = await con.fetchval("INSERT INTO asm_targets(name,base_url) VALUES('fixture','http://fixture.test') RETURNING id")
            await con.execute("INSERT INTO asm_exposures(target_id,identifier,asset_type,source) VALUES($1,'http://fixture.test/ftp','exposed_file','asm_prescan')", target)
            for task in (running, hidden):
                session = await con.fetchval("INSERT INTO agent_sessions(exploration_id,agent) VALUES($1,'worker') RETURNING id", task)
                await con.execute("INSERT INTO agent_events(session_id,kind,run_id) VALUES($1,'tool_start','fixture')", session)
                await con.execute("INSERT INTO activity(exploration_id,worker,kind,summary) VALUES($1,'worker','text','fixture activity')", task)
            return big, running, hidden

    async def test_global_counts_exclude_conversations_and_preserve_bigint_ids(self):
        big, running, hidden = await self.seed()
        result = await OverviewReads(self.pool).snapshot()
        self.assertEqual(result['summary']['tasks_total'], 2)
        self.assertEqual(result['summary']['running_tasks'], 1)
        self.assertEqual(result['summary']['findings_total'], 2)
        self.assertEqual(result['summary']['critical_findings'], 0)
        self.assertEqual(result['severity']['high'], 1)
        self.assertEqual(result['severity']['unrated'], 1)
        self.assertEqual(result['summary']['exposures_total'], 1)
        self.assertEqual(result['exposure_types'], [{'type': 'exposed_file', 'count': 1}])
        self.assertEqual(result['summary']['tool_calls'], 1)
        self.assertEqual({task['id'] for task in result['recent_tasks']}, {str(big), str(running)})
        self.assertTrue(all(finding['task_id'] == str(big) for finding in result['recent_findings']))
        self.assertEqual(len(result['activity']), 1)
        self.assertEqual(result['activity'][0]['task_id'], str(running))
        self.assertEqual(sum(day['tasks'] for day in result['trend']), 2)
        self.assertEqual(sum(day['findings'] for day in result['trend']), 2)

    async def test_period_and_timezone_do_not_change_all_time_statistics(self):
        big, running, hidden = await self.seed()
        async with self.pool.acquire() as con:
            await con.execute("UPDATE explorations SET created_at=now()-interval '10 days' WHERE id=$1", big)
            await con.execute("UPDATE exploration_nodes SET created_at=now()-interval '10 days' WHERE exploration_id=$1", big)
            today = await con.fetchval("SELECT timezone('Asia/Ho_Chi_Minh',now())::date")
        week = await OverviewReads(self.pool).snapshot(7)
        month = await OverviewReads(self.pool).snapshot(30)
        self.assertEqual(week['summary'], month['summary'])
        self.assertEqual(week['trend'][-1]['day'], today)
        self.assertEqual(sum(day['tasks'] for day in week['trend']), 1)
        self.assertEqual(sum(day['tasks'] for day in month['trend']), 2)
        self.assertEqual(sum(day['findings'] for day in week['trend']), 0)
        self.assertEqual(sum(day['findings'] for day in month['trend']), 2)

    async def test_http_auth_validation_and_string_ids(self):
        big, running, hidden = await self.seed()
        app = FastAPI(); app.state.pool = self.pool; app.include_router(router)
        with patch.dict(os.environ, {'DREAM_API_TOKEN': 'dashboard-test-token'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                self.assertEqual((await client.get('/api/overview')).status_code, 401)
                headers = {'Authorization': 'Bearer dashboard-test-token'}
                for days in (7, 30, 90, 180, 365):
                    response = await client.get('/api/overview', params={'days': days}, headers=headers)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.headers['cache-control'], 'no-store')
                    self.assertEqual(len(response.json()['token_usage']['daily']), days)
                    self.assertTrue(all(isinstance(task['id'], str) for task in response.json()['recent_tasks']))
                self.assertEqual((await client.get('/api/overview?days=8', headers=headers)).status_code, 422)
                self.assertEqual((await client.get('/api/overview?days=abc', headers=headers)).status_code, 422)

    async def test_token_traffic_and_goal_metrics_use_recorded_data(self):
        big, running, hidden = await self.seed()
        async with self.pool.acquire() as con:
            session = await con.fetchval('SELECT id FROM agent_sessions WHERE exploration_id=$1', running)
            for model, inputs, cached, outputs, run in [('fixture-a',100,70,20,'a'),('fixture-b',40,10,5,'b')]:
                message = {'type':'ai','data':{'content':'not exported','usage_metadata':{'input_tokens':inputs,'output_tokens':outputs,'input_token_details':{'cache_read':cached}},'response_metadata':{'model_name':model}}}
                # Alternative completions share a call: only the first candidate is counted.
                await con.execute("INSERT INTO agent_events(session_id,kind,run_id,data) VALUES($1,'model_response',$2,$3)",session,run,{'generations':[[message,message]]})
            await con.execute("INSERT INTO agent_events(session_id,kind,run_id,data) VALUES($1,'model_response','unknown',$2)",session,{'generations':[[{'type':'ai','data':{'content':'no usage'}}]]})
            for status in (200,201,403,500):
                await con.execute("INSERT INTO evidence(exploration_id,method,status) VALUES($1,'GET',$2)",running,status)
            await con.execute("INSERT INTO evidence(exploration_id,method,status) VALUES($1,'GET',200)",hidden)
            for state in ('met','open'):
                await con.execute("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'goal',$2,'{}')",running,state)
            await con.execute("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'intent','running','{}')",running)
        result = await OverviewReads(self.pool).snapshot(30)
        self.assertEqual(result['summary']['traffic_total'], 4)
        self.assertEqual({row['label']:row['count'] for row in result['traffic_status']}, {'2xx':2,'4xx':1,'5xx':1})
        usage = result['token_usage']
        self.assertTrue(usage['available'])
        self.assertEqual(usage['all_time']['input_tokens'], 140)
        self.assertEqual(usage['all_time']['output_tokens'], 25)
        self.assertEqual(usage['all_time']['cache_read_tokens'], 80)
        self.assertEqual(usage['measured_calls'], 2)
        self.assertEqual(usage['unmetered_calls'], 1)
        self.assertEqual(len(usage['models']), 2)
        self.assertEqual(sum(row['input_tokens'] for row in usage['daily']),140)
        task = next(row for row in result['recent_tasks'] if row['id']==str(running))
        self.assertEqual((task['goals_met'],task['goals_total'],task['in_flight']),(1,2,1))
        self.assertTrue(result['system']['approvals_available'])
        self.assertEqual(result['system']['pending_approvals'], 0)


if __name__ == '__main__':
    unittest.main()
