"""Task workspace read contracts in a private PostgreSQL schema; no agent runs."""
import os
import unittest
import uuid

import asyncpg

from dream.application_reads import ApplicationReads
from dream.graph_reader import GraphNotFound
from dream.storage.db import _SCHEMA, _init_connection


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set dedicated DREAM_TEST_PG_DSN')
class TaskWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'dream_workspace_test_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        await self.admin.execute(f'CREATE SCHEMA {self.schema}')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'], min_size=1, max_size=3,
            init=_init_connection, server_settings={'search_path': self.schema + ',public'})
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.read = ApplicationReads(self.pool)

    async def asyncTearDown(self):
        await self.pool.close()
        await self.admin.execute(f'DROP SCHEMA {self.schema} CASCADE')
        await self.admin.close()

    async def seed(self):
        async with self.pool.acquire() as con:
            task = 9007199254740993
            await con.execute("INSERT INTO explorations(id,goal) VALUES($1,'Workspace test')", task)
            session = await con.fetchval("INSERT INTO agent_sessions(exploration_id,agent) VALUES($1,'worker') RETURNING id", task)
            other = await con.fetchval("INSERT INTO explorations(goal) VALUES('Other task') RETURNING id")
            return task, session, other

    async def test_planner_channel_merges_goal_setup_and_rounds_with_older_history(self):
        task, worker, _ = await self.seed()
        async with self.pool.acquire() as con:
            ids=[]
            for role,phase in [('goals','run'),('planner','round-1'),('planner','round-2')]:
                sid=await con.fetchval("INSERT INTO agent_sessions(exploration_id,agent,phase,state,ended_at) VALUES($1,$2,$3,'completed',now()) RETURNING id",task,role,phase)
                ids.append(await con.fetchval("INSERT INTO agent_events(session_id,kind,run_id,name) VALUES($1,'tool_start','shared',$2) RETURNING id",sid,phase))
                ids.append(await con.fetchval("INSERT INTO agent_events(session_id,kind,run_id,data) VALUES($1,'model_response','model',$2) RETURNING id",sid,{'generations':[[{'data':{'usage_metadata':{'input_tokens':100,'output_tokens':20,'input_token_details':{'cache_read':70}},'response_metadata':{'model_name':'fixture-model'}}}]]}))
            await con.execute("INSERT INTO agent_events(session_id,kind,run_id) VALUES($1,'model_request','worker-only')",worker)
        latest=await self.read.agent_history(task,agent='planner',latest=True,limit=2)
        self.assertEqual([int(e['id']) for e in latest['events']],ids[-2:])
        self.assertTrue(latest['has_older'])
        older=await self.read.agent_history(task,agent='planner',before_id=int(latest['next_before_id']),limit=4)
        self.assertEqual([int(e['id']) for e in older['events']],ids[:-2])
        self.assertFalse(older['has_older'])
        self.assertEqual(latest['summary']['runs'],3)
        self.assertEqual(latest['summary']['state'],'completed')
        self.assertEqual(latest['summary']['models'],['fixture-model'])
        self.assertEqual(latest['summary']['usage']['input_tokens'],300)
        self.assertEqual(latest['summary']['usage']['cache_read_tokens'],210)
        self.assertEqual(latest['summary']['usage']['output_tokens'],60)
        self.assertTrue(all(e['agent'] in ('goals','planner') for e in latest['events']+older['events']))

    async def test_worker_channel_merges_run_and_settlement_but_isolates_intents_and_tasks(self):
        task, worker, other=await self.seed()
        async with self.pool.acquire() as con:
            intent=await con.fetchval("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'intent','exhausted','{}') RETURNING id",task)
            foreign=await con.fetchval("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'intent','open','{}') RETURNING id",other)
            await con.execute('UPDATE agent_sessions SET node_id=$2 WHERE id=$1',worker,intent)
            settling=await con.fetchval("INSERT INTO agent_sessions(exploration_id,agent,node_id,phase) VALUES($1,'worker',$2,'settlement') RETURNING id",task,intent)
            for sid in (worker,settling):await con.execute("INSERT INTO agent_events(session_id,kind,run_id) VALUES($1,'model_request','same-run')",sid)
        result=await self.read.agent_history(task,agent='worker',node_id=intent,latest=True)
        self.assertEqual({e['session_id'] for e in result['events']},{str(worker),str(settling)})
        self.assertEqual(result['summary']['state'],'exhausted')
        self.assertIsNone(result['summary']['usage'])
        async with self.pool.acquire() as con:
            newest=await con.fetchval("INSERT INTO agent_events(session_id,kind,run_id) VALUES($1,'model_response','tail') RETURNING id",settling)
        tail=await self.read.agent_history(task,agent='worker',node_id=intent,after_id=int(result['next_after_id']))
        self.assertEqual([e['id'] for e in tail['events']],[str(newest)])
        with self.assertRaises(GraphNotFound):await self.read.agent_history(other,agent='worker',node_id=intent)
        with self.assertRaises(GraphNotFound):await self.read.agent_history(task,agent='worker',node_id=foreign)
        with self.assertRaises(ValueError):await self.read.agent_history(task,agent='worker')
        with self.assertRaises(ValueError):await self.read.agent_history(task,agent='planner',node_id=intent)

    async def test_metrics_do_not_multiply_workers_or_include_other_tasks(self):
        task, session, other = await self.seed()
        async with self.pool.acquire() as con:
            for kind, state, payload in [('goal', 'met', {}), ('goal', 'open', {}),
                ('finding', 'confirmed', {'severity': 'high'}), ('finding', 'dismissed', {'severity': 'critical'})]:
                await con.execute('INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,$2,$3,$4)', task, kind, state, payload)
            await con.execute("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'finding','confirmed','{}')", other)
            for index in range(4):
                await con.execute("INSERT INTO agent_events(session_id,kind,run_id) VALUES($1,'tool_start',$2)",session,str(index))
            await con.execute("INSERT INTO agent_events(session_id,kind,run_id,data) VALUES($1,'model_response','model',$2)",session,
                {'generations': [[{'data': {'usage_metadata': {'input_tokens': 100, 'output_tokens': 20, 'input_token_details': {'cache_read': 70}}}}]]})
        result = await self.read.task_summary(task)
        self.assertEqual(result['id'], str(task))
        self.assertEqual((result['goals_met'], result['goals_total']), (1, 2))
        self.assertEqual((result['findings'], result['critical'], result['high']), (1, 0, 1))
        self.assertEqual(result['running_workers'], 1)
        self.assertEqual(result['tool_calls'], 4)
        self.assertEqual(result['usage']['input_tokens'], 100)
        self.assertEqual(result['usage']['cache_read_tokens'], 70)
        async with self.pool.acquire() as con:
            await con.execute("UPDATE agent_sessions SET state='completed',ended_at=now() WHERE id=$1",session)
        self.assertEqual((await self.read.task_summary(task))['running_workers'], 0)

    async def test_latest_older_and_tail_join_without_gaps(self):
        task, session, other = await self.seed()
        async with self.pool.acquire() as con:
            for index in range(7):
                await con.execute("INSERT INTO agent_events(session_id,kind,run_id) VALUES($1,'model_request',$2)",session,str(index))
        latest = await self.read.session_events(task,session,latest=True,limit=3)
        self.assertTrue(latest['has_older'])
        self.assertFalse(latest['has_more'])
        self.assertEqual([int(e['id']) for e in latest['events']], sorted(int(e['id']) for e in latest['events']))
        older = await self.read.session_events(task,session,before_id=int(latest['next_before_id']),limit=3)
        oldest = await self.read.session_events(task,session,before_id=int(older['next_before_id']),limit=3)
        self.assertFalse(oldest['has_older'])
        ids = [e['id'] for page in (oldest,older,latest) for e in page['events']]
        self.assertEqual(len(set(ids)),7)
        async with self.pool.acquire() as con:
            newest = await con.fetchval("INSERT INTO agent_events(session_id,kind,run_id) VALUES($1,'model_request','new') RETURNING id",session)
        tail = await self.read.session_events(task,session,after_id=int(latest['next_after_id']))
        self.assertEqual([e['id'] for e in tail['events']],[str(newest)])
        with self.assertRaises(GraphNotFound):await self.read.session_events(other,session,latest=True)

    async def test_task_list_totals_match_search_and_exclude_private_conversations(self):
        task, _, _ = await self.seed()
        async with self.pool.acquire() as con:
            await con.execute("INSERT INTO explorations(goal,conversation_only) VALUES('Workspace private',true)")
        result = await self.read.tasks(q='Workspace',limit=1)
        self.assertEqual(result['total'],1)
        self.assertEqual(result['tasks'][0]['id'],str(task))
        self.assertFalse(result['has_more'])
        self.assertIsNone(result['tasks'][0]['usage'])

    async def test_task_state_filter_uses_lifecycle_and_terminal_result(self):
        task, _, other = await self.seed()
        async with self.pool.acquire() as con:
            await con.execute("INSERT INTO task_executions(exploration_id,state,mode,workers,control_action) VALUES($1,'running','bootstrap',1,'pause')",task)
            await con.execute("INSERT INTO task_executions(exploration_id,state,mode,workers) VALUES($1,'completed','bootstrap',1)",other)
            await con.execute("UPDATE explorations SET status='achieved' WHERE id=$1",other)
        self.assertEqual((await self.read.tasks(state='running'))['total'],0)
        paused = await self.read.tasks(state='pausing')
        self.assertEqual(paused['total'],1)
        self.assertEqual(paused['tasks'][0]['id'],str(task))
        completed = await self.read.tasks(state='achieved')
        self.assertEqual(completed['total'],1)
        self.assertEqual(completed['tasks'][0]['id'],str(other))
        with self.assertRaises(ValueError):await self.read.tasks(state='invented')

    async def test_broadcast_newest_first_can_page_older_and_search_id(self):
        task, _, other = await self.seed()
        async with self.pool.acquire() as con:
            ids=[]
            for index in range(5):
                ids.append(await con.fetchval("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'fact','confirmed',$2) RETURNING id",task,{'summary':f'Fact {index}'}))
            await con.execute("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'fact','confirmed','{}')",other)
        latest=await self.read.nodes(task,latest=True,limit=2)
        self.assertEqual([n['id'] for n in latest['nodes']],[str(i) for i in reversed(ids[-2:])])
        before=int(latest['next_before_id'])
        older=await self.read.nodes(task,before_id=before,limit=2)
        self.assertTrue(set(n['id'] for n in latest['nodes']).isdisjoint(n['id'] for n in older['nodes']))
        result=await self.read.nodes(task,q=str(ids[0]),kind='fact')
        self.assertIn(str(ids[0]),[n['id'] for n in result['nodes']])
