"""Durable worker recovery and task ownership on isolated PostgreSQL only."""
import asyncio
from dataclasses import replace
import os
from pathlib import Path
import sys
import tempfile
import contextlib
import io
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import unittest
import uuid
from unittest.mock import AsyncMock, patch

import asyncpg
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool

from test_agent_context import ContextChatModel
from dream.agents.worker import build_worker_agent
from dream.checkpoints import PostgresCheckpointSaver
from dream.config import CONFIG
from dream.engine.engine import Engine
from dream.recovery import TaskOwner, TaskBusy, RecoveryRequired, OwnershipLost, worker_resume_input
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.tools import harden
from dream import main as cli


class RecoveryCliTests(unittest.IsolatedAsyncioTestCase):
    async def test_bad_resume_options_do_not_open_database(self):
        for args in (['--resume', '0'], ['--resume', '1', '--goal', 'bad'],
                     ['--ack-interrupted', '1'], ['--resume', '1', '--desc', 'changed goal']):
            with patch.object(sys, 'argv', ['dream', *args]), patch.object(cli, 'create_pool', new=AsyncMock()) as pool, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    await cli.amain()
                pool.assert_not_awaited()

    async def test_resume_keeps_complete_batches_and_discards_unfinished_tail(self):
        start = HumanMessage('original')
        call = AIMessage(content='', tool_calls=[
            {'name': 'local_echo', 'args': {'value': 'a'}, 'id': 'a'},
            {'name': 'local_echo', 'args': {'value': 'b'}, 'id': 'b'}])
        a, b = ToolMessage('result a', tool_call_id='a'), ToolMessage('result b', tool_call_id='b')
        for tail, retained in (([], []), ([call], []), ([call, a], []), ([call, a, b], [call, a, b])):
            with self.subTest(results=len(tail)):
                original = [start, *tail]
                inputs = worker_resume_input(original)['messages']
                self.assertEqual(inputs[1:-1], [start, *retained])
                self.assertEqual(inputs[-1].content, 'Continue execution.')
                self.assertEqual(original, [start, *tail])

    async def test_resume_keeps_valid_result_and_replies_to_invalid_parallel_call(self):
        assistant = AIMessage(content='', tool_calls=[
            {'name': 'local_echo', 'args': {'value': 'ok'}, 'id': 'valid'}],
            invalid_tool_calls=[{'name': 'local_echo', 'args': '{broken',
                                 'id': 'invalid', 'error': 'JSONDecodeError'}])
        inputs = worker_resume_input([HumanMessage('start'), assistant,
                                      ToolMessage('ok', tool_call_id='valid')])['messages']
        self.assertEqual([m.tool_call_id for m in inputs if isinstance(m, ToolMessage)],
                         ['invalid', 'valid'])
        self.assertEqual(inputs[-1].content, 'Continue execution.')


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set a dedicated DREAM_TEST_PG_DSN')
class RecoveryPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'dream_recovery_test_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'], init=_init_connection,
                                           min_size=2, max_size=6,
                                           server_settings={'search_path': f'"{self.schema}", pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, 'recover local scripted task')
        await self.store.add_goal('local outcome')
        self.iid = await self.store.add_intent('local echo work')
        self.config = {'configurable': {'thread_id': f'intent-{self.iid}'}, 'recursion_limit': 20}
        self.echoes = []
        async def local_echo(value: str):
            """Record a harmless local observation."""
            self.echoes.append(value)
            return 'echo:' + value
        self.domain = lambda *_: [StructuredTool.from_function(coroutine=local_echo, name='local_echo')]

    def fresh(self):
        return Store(self.pool, self.store.exp_id)

    def builder(self, store, responses):
        with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=responses)):
            return build_worker_agent(store, self.iid, 'test', self.domain(), '.', 'Local test agent')

    async def seed_checkpoint(self, *, pending_tool=False, completed=False):
        owned = self.fresh()
        async with TaskOwner(owned) as owner:
            await owner.prepare_budget()
            await owned.claim_next('old-process')
            messages = [AIMessage(content='finished')] if completed else [AIMessage(content='', tool_calls=[
                {'name': 'local_echo', 'args': {'value': 'once'}, 'id': 'original-call'}]), AIMessage(content='finished')]
            agent = self.builder(owned, messages)
            kwargs = {} if completed else ({'interrupt_before': ['tools']} if pending_tool else {'interrupt_after': ['tools']})
            await agent.ainvoke({'messages': [HumanMessage('original input')]}, config=self.config,
                                durability='sync', **kwargs)

    async def test_checkpoint_continues_model_after_completed_tool_without_replaying_it(self):
        await self.seed_checkpoint()
        self.assertEqual(self.echoes, ['once'])
        owned = self.fresh()
        async with TaskOwner(owned, resume=True) as owner:
            engine = Engine(owned, 'recover', self.domain, workers=1)
            with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=[AIMessage(content='resumed final')])):
                await engine._recover_intents(owner)
                intent = await owned.claim_next('new-process')
                await engine._execute_intent('new-process', intent)
        self.assertEqual(self.echoes, ['once'])
        snapshot = await self.builder(self.store, []).aget_state(self.config)
        self.assertEqual(snapshot.values['messages'][-1].content, 'resumed final')
        self.assertEqual(sum(isinstance(m, HumanMessage) for m in snapshot.values['messages']), 2)
        self.assertEqual(snapshot.values['messages'][-2].content, 'Continue execution.')
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'done')

    async def test_pending_tool_tail_is_discarded_and_model_continues_without_manual_skip(self):
        await self.seed_checkpoint(pending_tool=True)
        original = await self.builder(self.store, []).aget_state(self.config)
        owned = self.fresh()
        async with TaskOwner(owned, resume=True) as owner:
            engine = Engine(owned, 'recover', self.domain)
            with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=[AIMessage(content='continued')])):
                await engine._recover_intents(owner)
                await engine._execute_intent('new-process', await owned.claim_next('new-process'))
        self.assertEqual(self.echoes, [])
        snapshot = await self.builder(self.store, []).aget_state(self.config)
        self.assertEqual([m.content for m in snapshot.values['messages']], ['original input', 'Continue execution.', 'continued'])
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'done')
        self.assertEqual(await self.store.list_constraints(), [])
        historical = await self.builder(self.store, []).aget_state(original.config)
        self.assertEqual(historical.values['messages'][-1].tool_calls[0]['id'], 'original-call')

    async def test_model_can_choose_a_new_tool_call_after_resume(self):
        await self.seed_checkpoint(pending_tool=True)
        owned = self.fresh()
        async with TaskOwner(owned, resume=True) as owner:
            engine = Engine(owned, 'recover', self.domain)
            responses = [AIMessage(content='', tool_calls=[
                {'name': 'local_echo', 'args': {'value': 'once'}, 'id': 'new-call'}]), AIMessage(content='continued')]
            with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=responses)):
                await engine._recover_intents(owner)
                await engine._execute_intent('new-process', await owned.claim_next('new-process'))
        self.assertEqual(self.echoes, ['once'])
        snapshot = await self.builder(self.store, []).aget_state(self.config)
        self.assertEqual([call['id'] for m in snapshot.values['messages'] if isinstance(m, AIMessage)
                          for call in m.tool_calls], ['new-call'])

    async def test_old_review_list_is_reopened_by_normal_resume(self):
        await self.seed_checkpoint(pending_tool=True)
        async with self.pool.acquire() as con:
            await con.execute("UPDATE exploration_nodes SET state='blocked',payload=payload-'_resume_pending' WHERE id=$1", self.iid)
            await con.execute('UPDATE task_runtime SET review_ids=$2 WHERE exploration_id=$1', self.store.exp_id, [self.iid])
        owned = self.fresh()
        async with TaskOwner(owned, resume=True) as owner:
            self.assertEqual(owner.candidates, [self.iid])
            self.assertEqual(await owner.conn.fetchval('SELECT review_ids FROM task_runtime WHERE exploration_id=$1', self.store.exp_id), [])
            engine = Engine(owned, 'recover', self.domain)
            with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=[AIMessage(content='continued')])):
                await engine._recover_intents(owner)
                await engine._execute_intent('new-process', await owned.claim_next('new-process'))
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'done')

    async def test_partial_parallel_results_do_not_replay_pending_tasks(self):
        done = asyncio.Event()
        calls = []
        async def partial(value: str):
            """Finish one local tool while its sibling remains pending."""
            calls.append(value)
            if value == 'fast':
                done.set()
                return 'fast result'
            await asyncio.Event().wait()
        self.domain = lambda *_: [StructuredTool.from_function(coroutine=partial, name='partial')]
        owned = self.fresh()
        async with TaskOwner(owned) as owner:
            await owner.prepare_budget()
            await owned.claim_next('old-process')
            agent = self.builder(owned, [AIMessage(content='', tool_calls=[
                {'name': 'partial', 'args': {'value': value}, 'id': value} for value in ('fast', 'slow')])])
            task = asyncio.create_task(agent.ainvoke({'messages': [HumanMessage('original input')]},
                                                    config=self.config, durability='sync'))
            try:
                await asyncio.wait_for(done.wait(), 5)
                async with asyncio.timeout(5):
                    while True:
                        snapshot = await agent.aget_state(self.config)
                        if any(isinstance(m, ToolMessage) for m in snapshot.values.get('messages', [])):
                            break
                        await asyncio.sleep(0.02)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        previous_calls = list(calls)
        owned = self.fresh()
        async with TaskOwner(owned, resume=True) as owner:
            engine = Engine(owned, 'recover', self.domain)
            with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=[AIMessage(content='continued')])):
                await engine._recover_intents(owner)
                await engine._execute_intent('new-process', await owned.claim_next('new-process'))
        self.assertEqual(calls, previous_calls)
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'done')
        snapshot = await self.builder(self.store, []).aget_state(self.config)
        self.assertFalse(any(isinstance(m, ToolMessage) for m in snapshot.values['messages']))
        self.assertFalse(any(isinstance(m, AIMessage) and m.tool_calls for m in snapshot.values['messages']))

    async def test_completed_checkpoint_does_not_call_model_again(self):
        await self.seed_checkpoint(completed=True)
        owned = self.fresh()
        async with TaskOwner(owned, resume=True) as owner:
            with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=[])):
                await Engine(owned, 'recover', self.domain)._recover_intents(owner)
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'done')

    async def test_missing_checkpoint_starts_from_graph_and_preserves_old_events(self):
        owned = self.fresh()
        async with TaskOwner(owned) as owner:
            await owner.prepare_budget()
            await owned.claim_next('old-process')
            fact = await owned.record_fact(self.iid, 'previous observation')
            session = await owned.start_agent_session('worker', self.iid)
            event = await owned.append_agent_event(session, 'tool_start', 'old-call', None, 'local_echo', {'value': 'once'})
        owned = self.fresh()
        async with TaskOwner(owned, resume=True) as owner:
            engine = Engine(owned, 'recover', self.domain)
            with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=[AIMessage(content='fresh continuation')])):
                await engine._recover_intents(owner)
                intent = await owned.claim_next('new-process')
                self.assertNotIn('_resume_pending', intent['payload'])
                await engine._execute_intent('new-process', intent)
        self.assertEqual((await self.store.node_detail(fact))['payload']['summary'], 'previous observation')
        history = await self.store.read_agent_events(intent_id=self.iid)
        self.assertTrue(any(e['id'] == event for e in history['events']))
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'done')

    async def test_unreadable_checkpoint_still_reports_a_runtime_error(self):
        await self.seed_checkpoint(pending_tool=True)
        async with self.pool.acquire() as con:
            await con.execute("UPDATE agent_checkpoints SET library_version='incompatible' WHERE exploration_id=$1", self.store.exp_id)
        owned = self.fresh()
        async with TaskOwner(owned, resume=True) as owner:
            with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=[])):
                with self.assertRaisesRegex(RecoveryRequired, 'original runtime'):
                    await Engine(owned, 'recover', self.domain)._recover_intents(owner)
        self.assertEqual(self.echoes, [])
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'open')

    async def test_owner_lock_and_late_store_or_tool_are_fenced(self):
        owned = self.fresh()
        calls = []
        async def action():
            """No actual external operation."""
            calls.append(True)
            return 'ok'
        async with TaskOwner(owned) as owner:
            await owner.prepare_budget()
            tool = harden([StructuredTool.from_function(coroutine=action, name='action')])[0]
            other = await Store.create_task(self.pool, 'different task')
            with self.assertRaises(TaskBusy):
                await Engine(other, 'other', lambda *_: []).run()
            with self.assertRaises(TaskBusy):
                async with TaskOwner(self.fresh(), resume=True):
                    self.fail('second owner admitted')
        with self.assertRaises(OwnershipLost):
            await owned.record_fact(self.iid, 'late result')
        with self.assertRaises(OwnershipLost):
            await tool.ainvoke({})
        self.assertEqual(calls, [])
        async with TaskOwner(self.fresh(), resume=True):
            pass

    async def test_task_deadline_never_resets_and_expired_resume_does_not_build_agents(self):
        cfg = replace(CONFIG, deadline_seconds=0.05)
        with patch('dream.recovery.CONFIG', cfg):
            async with TaskOwner(self.fresh()) as owner:
                remaining = await owner.prepare_budget()
                self.assertLessEqual(remaining, 0.05)
        await asyncio.sleep(0.07)
        owned = self.fresh()
        async with TaskOwner(owned, resume=True):
            with patch('dream.engine.engine.agents.build_planner_agent') as planner, patch(
                    'dream.engine.engine.agents.build_worker_agent') as worker:
                await Engine(owned, 'recover', lambda *_: []).run()
            planner.assert_not_called()
            worker.assert_not_called()
        self.assertEqual(await self.store.status(), 'timeout')
        with self.assertRaises(RecoveryRequired):
            async with TaskOwner(self.fresh(), resume=True):
                pass

    async def test_intent_deadline_survives_claim_recovery_and_config_change(self):
        cfg = replace(CONFIG, run_timeout_seconds=20)
        owned = self.fresh()
        async with TaskOwner(owned) as owner:
            await owner.prepare_budget()
            with patch('dream.config.CONFIG', cfg):
                first = await owned.claim_next('first')
        owned = self.fresh()
        async with TaskOwner(owned, resume=True):
            with patch('dream.config.CONFIG', replace(CONFIG, run_timeout_seconds=999)):
                second = await owned.claim_next('second')
        self.assertLessEqual(second['run_remaining_seconds'], first['run_remaining_seconds'])
        self.assertLess(second['run_remaining_seconds'], 21)

    async def test_legacy_and_initializing_fail_without_redecomposition(self):
        with self.assertRaises(RecoveryRequired):
            async with TaskOwner(self.fresh(), resume=True):
                pass
        owned = self.fresh()
        async with TaskOwner(owned, initialize=True):
            pass
        with self.assertRaises(RecoveryRequired):
            async with TaskOwner(self.fresh(), resume=True):
                pass

    async def test_checkpoint_is_task_scoped_and_version_checked(self):
        await self.seed_checkpoint(completed=True)
        other = await Store.create_task(self.pool, 'other')
        self.assertIsNone(await PostgresCheckpointSaver(other).aget_tuple(self.config))
        async with self.pool.acquire() as con:
            await con.execute("UPDATE agent_checkpoints SET library_version='incompatible' WHERE exploration_id=$1", self.store.exp_id)
        with self.assertRaises(ValueError):
            await PostgresCheckpointSaver(self.store).aget_tuple(self.config)

    async def test_connection_loss_cancels_owner_and_releases_exclusive_lock(self):
        ready = asyncio.Event()
        owners = []
        async def run():
            owned = self.fresh()
            async with TaskOwner(owned) as owner:
                await owner.prepare_budget()
                owners.append((owner, owned))
                ready.set()
                await asyncio.Event().wait()
        task = asyncio.create_task(run())
        await asyncio.wait_for(ready.wait(), 5)
        owner, stale = owners[0]
        pid = owner.conn.get_server_pid()
        async with self.pool.acquire() as con:
            await con.execute('SELECT pg_terminate_backend($1)', pid)
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 7)
        with self.assertRaises(OwnershipLost):
            await stale.add_goal('stale writer must fail')
        async with TaskOwner(self.fresh(), resume=True):
            pass

    async def test_slow_fenced_transaction_does_not_look_like_owner_connection_loss(self):
        owned = self.fresh()
        async with TaskOwner(owned) as owner:
            async with owned.pool.acquire() as con:
                await asyncio.sleep(4.2)
                self.assertFalse(owner.lost)
                self.assertEqual(await con.fetchval('SELECT 1'), 1)

    async def crash_and_resume(self, mode):
        with tempfile.TemporaryDirectory() as temp:
            parts = urlsplit(os.environ['DREAM_TEST_PG_DSN'])
            query = dict(parse_qsl(parts.query))
            query['options'] = f'-csearch_path={self.schema},pg_catalog'
            env = dict(os.environ, DREAM_PG_DSN=urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(query),'')),
                       DREAM_PROXY='0', DREAM_AUTO_REPORT='0', DREAM_TRACE='0', DREAM_CMD_ENABLED='0',
                       DREAM_MODEL='invalid:no-provider', DREAM_DEADLINE='120', DREAM_RUN_TIMEOUT='60',
                       DREAM_DEBOUNCE='0', DREAM_HEARTBEAT='0.1', DREAM_WORKDIR=temp, DREAM_OUT_DIR=temp,
                       LANGSMITH_TRACING='false', PYTHONDONTWRITEBYTECODE='1')
            script = str(Path(__file__).parent / 'fixtures' / 'recovery_process.py')
            async def spawn(phase):
                return await asyncio.create_subprocess_exec(sys.executable,'-B',script,phase,str(self.store.exp_id),
                    cwd=str(Path(__file__).resolve().parents[1]), env=env,
                    stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            process = await spawn(mode)
            try:
                line = await asyncio.wait_for(process.stdout.readline(), 20)
                self.assertEqual(line.strip(), b'READY')
                process.kill()
                await asyncio.wait_for(process.communicate(), 10)
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.communicate()
            resumed = await spawn('resume')
            try:
                output, error = await asyncio.wait_for(resumed.communicate(), 25)
            finally:
                if resumed.returncode is None:
                    resumed.kill()
                    await resumed.communicate()
            async with self.pool.acquire() as con:
                self.assertEqual(await con.fetchval("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact'", self.store.exp_id), 1)
                self.assertEqual(await con.fetchval("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal'", self.store.exp_id), 1)
            return resumed.returncode, output.decode(errors='replace'), error.decode(errors='replace')

    async def test_real_process_kill_then_cli_resume_preserves_fact_and_does_not_repeat_tool(self):
        code, output, error = await self.crash_and_resume('safe')
        self.assertEqual(code, 0, error)
        self.assertIn('achieved', output)
        self.assertEqual(await self.store.status(), 'achieved')

    async def test_real_process_kill_during_tool_cli_continues_from_clean_history(self):
        code, output, error = await self.crash_and_resume('pending')
        self.assertEqual(code, 0, error)
        self.assertIn('achieved', output)
        self.assertEqual(await self.store.status(), 'achieved')
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'done')
