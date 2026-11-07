"""Operator history: real callback dispatch and PostgreSQL, without model/target access."""
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.tools import StructuredTool
from langgraph.prebuilt import create_react_agent

from test_agent_context import ContextChatModel
from dream import main as cli
from dream.agent_logging import AgentRecorder, configure_trace, format_event, invoke_agent
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection


def memory_store():
    return SimpleNamespace(exp_id=7, start_agent_session=AsyncMock(return_value=4),
                           append_agent_event=AsyncMock(return_value=1), finish_agent_session=AsyncMock())


class AgentLoggingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        config = patch('dream.agent_logging.CONFIG', SimpleNamespace(trace_agents=False))
        config.start()
        self.addCleanup(config.stop)

    async def asyncTearDown(self):
        configure_trace(False)

    async def test_callback_records_returned_content_not_provider_configuration(self):
        store = memory_store()
        recorder = AgentRecorder(store, 'worker', 8, 'run')
        await recorder.start({'messages': [HumanMessage('assigned task')]})
        run_id = uuid.uuid4()
        await recorder.on_chat_model_start({'api_key': 'CONFIG_SECRET'}, [[HumanMessage('actual input')]],
                                           run_id=run_id, invocation_params={'api_key': 'CONFIG_SECRET'})
        message = AIMessage(content='visible answer', additional_kwargs={'reasoning_content': 'provider returned this'})
        await recorder.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]), run_id=run_id)
        payload = json.dumps([call.args for call in store.append_agent_event.await_args_list])
        self.assertNotIn('CONFIG_SECRET', payload)
        self.assertIn('actual input', payload)
        self.assertIn('visible answer', payload)
        self.assertIn('provider returned this', payload)

    async def test_logging_failure_does_not_change_agent_result_and_marks_gap(self):
        store = memory_store()
        store.append_agent_event.side_effect = OSError('test DB error')
        agent = Mock(ainvoke=AsyncMock(return_value={'messages': []}))
        with self.assertLogs('dream.agent_log', level='WARNING'):
            self.assertEqual(await invoke_agent(agent, {'messages': []}, store=store, role='planner'), {'messages': []})
        self.assertFalse(store.finish_agent_session.await_args.args[2])
        self.assertEqual(store.append_agent_event.await_count, 1)

    async def test_cancel_and_error_are_saved_without_swallowing_failure(self):
        for failure in (asyncio.CancelledError(), RuntimeError('model failed')):
            store = memory_store()
            with self.assertRaises(type(failure)):
                await invoke_agent(Mock(ainvoke=AsyncMock(side_effect=failure)), {}, store=store, role='planner')
            state = 'interrupted' if isinstance(failure, asyncio.CancelledError) else 'error'
            self.assertEqual(store.finish_agent_session.await_args.args[1], state)

    async def test_live_trace_is_opt_in_and_preview_does_not_mutate_stored_payload(self):
        store = memory_store()
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            recorder = AgentRecorder(store, 'worker', 8, 'run')
            await recorder.start({})
        self.assertEqual(output.getvalue(), '')
        configure_trace(True)
        full = 'LONG_OUTPUT' * 1000 + '\x1b[31m'
        with contextlib.redirect_stderr(output):
            recorder = AgentRecorder(store, 'worker', 8, 'run')
            await recorder.start({})
            await recorder.emit('tool_end', 'test-tool', None, 'echo', {'output': full})
        self.assertIn('worker intent#8', output.getvalue())
        self.assertIn('[preview;', output.getvalue())
        self.assertEqual(store.append_agent_event.await_args.args[-1]['output'], full)
        # Console escapes control characters, including terminal escape sequences.
        self.assertNotIn('\x1b', format_event({'task_id': 7, 'agent': 'worker', 'kind': 'tool_end', 'data': {'x': '\x1b[31m'}}))

    async def test_existing_callbacks_are_retained(self):
        from langchain_core.callbacks import AsyncCallbackHandler
        existing = AsyncCallbackHandler()
        agent = Mock(ainvoke=AsyncMock(return_value={}))
        await invoke_agent(agent, {}, store=memory_store(), role='goals', config={'callbacks': [existing]})
        callbacks = agent.ainvoke.await_args.kwargs['config']['callbacks']
        self.assertIs(callbacks[0], existing)
        self.assertIsInstance(callbacks[1], AgentRecorder)

    async def test_invalid_log_cli_options_fail_before_database_or_model(self):
        for arguments in (['--logs', '-1'], ['--logs', '1', '--goal', 'wrong mode'],
                          ['--logs', '1', '--limit', '101'], ['--intent', '2']):
            with patch.object(sys, 'argv', ['dream', *arguments]), \
                    patch.object(cli, 'create_pool', new=AsyncMock()) as pool, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    await cli.amain()
                self.assertEqual(raised.exception.code, 2)
                pool.assert_not_awaited()


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set a dedicated DREAM_TEST_PG_DSN')
class AgentLoggingPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'dream_agent_log_test_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'], init=_init_connection,
                                           min_size=2, max_size=4,
                                           server_settings={'search_path': f'"{self.schema}", pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, 'operator history')
        self.intent = await self.store.add_intent('one intent')

    def scripted_agent(self):
        async def echo(value: str):
            """Return a local value only."""
            return 'TOOL_RESPONSE:' + value
        tool = StructuredTool.from_function(coroutine=echo, name='local_echo')
        model = ContextChatModel(responses=[
            AIMessage(content='Calling local tool', tool_calls=[{'name': 'local_echo', 'args': {'value': 'CaseSensitive'}, 'id': 'call-echo'}]),
            AIMessage(content='Final visible answer')])
        return create_react_agent(model, [tool])

    async def test_real_langgraph_full_history_pairs_tools_and_keeps_agent_traces_separate(self):
        await invoke_agent(self.scripted_agent(), {'messages': [HumanMessage('Use local tool')]},
                           store=self.store, role='worker', node_id=self.intent)
        page = await self.store.read_agent_events(intent_id=self.intent)
        kinds = [e['kind'] for e in page['events']]
        self.assertEqual(kinds, ['session_start', 'model_request', 'model_response', 'tool_start',
                                 'tool_end', 'model_request', 'model_response', 'session_end'])
        start = next(e for e in page['events'] if e['kind'] == 'tool_start')
        end = next(e for e in page['events'] if e['kind'] == 'tool_end')
        self.assertEqual(start['run_id'], end['run_id'])
        self.assertEqual(end['data']['output']['data']['tool_call_id'], 'call-echo')
        self.assertEqual(end['data']['output']['data']['content'], 'TOOL_RESPONSE:CaseSensitive')
        self.assertEqual(page['sessions'][0]['state'], 'completed')
        self.assertTrue(page['sessions'][0]['log_complete'])
        self.assertEqual((await self.store.get_worker_trace(self.intent))['steps'], [])
        self.assertEqual(await self.store.search_worker_traces('Final visible'), [])

    async def test_concurrent_intents_cursor_is_complete_and_other_tasks_are_excluded(self):
        second = await self.store.add_intent('another intent')
        other = await Store.create_task(self.pool, 'foreign')
        foreign_intent = await other.add_intent('foreign intent')
        await asyncio.gather(*[invoke_agent(self.scripted_agent(), {'messages': [HumanMessage('local')]},
                              store=s, role='worker', node_id=n)
                              for s, n in ((self.store, self.intent), (self.store, second), (other, foreign_intent))])
        ids, cursor = [], 0
        while True:
            page = await self.store.read_agent_events(after_id=cursor, limit=3)
            ids.extend(e['id'] for e in page['events'])
            cursor = page['next_after_id']
            if not page['has_more']:
                break
        self.assertEqual(len(ids), 16)
        self.assertEqual(ids, sorted(set(ids)))
        self.assertEqual(len((await self.store.read_agent_events(intent_id=self.intent))['events']), 8)
        with self.assertRaises(ValueError):
            await self.store.read_agent_events(intent_id=foreign_intent)
        sid = page['sessions'][0]['id']
        with self.assertRaises(ValueError):
            await other.append_agent_event(sid, 'tool_start', 'bad', None, None, {})

    async def test_role_validation_closed_sessions_dedup_and_payload_nuls(self):
        for agent, node in (('worker', None), ('planner', self.intent), ('reporter', self.intent), ('unknown', None)):
            with self.assertRaises(ValueError):
                await self.store.start_agent_session(agent, node)
        sid = await self.store.start_agent_session('worker', self.intent)
        one = await self.store.append_agent_event(sid, 'tool_start', 'run1', None, 'echo', {'x': 'a\x00b'})
        self.assertIsNotNone(one)
        self.assertIsNone(await self.store.append_agent_event(sid, 'tool_start', 'run1', None, 'echo', {}))
        self.assertEqual((await self.store.read_agent_events())['events'][0]['data']['x'], 'ab')
        await self.store.finish_agent_session(sid, 'completed', True, {})
        with self.assertRaises(ValueError):
            await self.store.append_agent_event(sid, 'tool_end', 'run1', None, None, {})
        for kwargs in ({'limit': 0}, {'limit': 101}, {'after_id': -1}, {'after_id': True}):
            with self.assertRaises(ValueError):
                await self.store.read_agent_events(**kwargs)

    async def test_interrupted_tool_is_visible_and_session_not_falsely_completed(self):
        started = asyncio.Event()
        async def wait_forever():
            """Wait for cancellation without any external action."""
            started.set()
            await asyncio.Event().wait()
        agent = create_react_agent(ContextChatModel(responses=[AIMessage(content='', tool_calls=[
            {'name': 'wait_forever', 'args': {}, 'id': 'call-wait'}])]),
            [StructuredTool.from_function(coroutine=wait_forever, name='wait_forever')])
        task = asyncio.create_task(invoke_agent(agent, {'messages': [HumanMessage('wait')]},
                                              store=self.store, role='worker', node_id=self.intent))
        await asyncio.wait_for(started.wait(), 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        page = await self.store.read_agent_events()
        self.assertEqual(page['sessions'][0]['state'], 'interrupted')
        self.assertIn('tool_start', [e['kind'] for e in page['events']])
        self.assertNotIn('tool_end', [e['kind'] for e in page['events']])

    async def test_all_roles_and_settlement_have_separate_sessions(self):
        finding = await self.store.report_finding(self.intent, 'local finding')
        for role, owner, phase in (('goals', None, 'run'), ('planner', None, 'round-1'),
                                    ('worker', self.intent, 'run'), ('worker', self.intent, 'settlement'),
                                    ('reporter', finding, 'run'), ('retester', finding, 'run')):
            await invoke_agent(Mock(ainvoke=AsyncMock(return_value={})), {}, store=self.store,
                               role=role, node_id=owner, phase=phase)
        sessions = (await self.store.read_agent_events())['sessions']
        self.assertEqual(len(sessions), 6)
        self.assertEqual({s['agent'] for s in sessions}, {'goals', 'planner', 'worker', 'reporter', 'retester'})
        self.assertEqual([s['phase'] for s in sessions if s['agent'] == 'worker'], ['settlement', 'run'])

    async def test_model_error_is_recorded_and_rethrown(self):
        model = ContextChatModel(responses=[])
        # The scripted model raises IndexError when asked for a nonexistent response.
        with self.assertRaises(IndexError):
            await invoke_agent(create_react_agent(model, []), {'messages': [HumanMessage('fail locally')]},
                               store=self.store, role='planner')
        page = await self.store.read_agent_events()
        self.assertIn('model_error', [e['kind'] for e in page['events']])
        self.assertEqual(page['sessions'][0]['state'], 'error')

    async def test_tool_error_has_the_same_run_id_as_its_start(self):
        async def fail_local():
            """Raise a local error, without touching any target."""
            raise ValueError('local tool failed')
        model = ContextChatModel(responses=[AIMessage(content='', tool_calls=[
            {'name': 'fail_local', 'args': {}, 'id': 'call-fail'}]), AIMessage(content='Tool failed; no conclusion')])
        agent = create_react_agent(model, [StructuredTool.from_function(coroutine=fail_local, name='fail_local')])
        try:
            await invoke_agent(agent, {'messages': [HumanMessage('local failure')]}, store=self.store,
                               role='worker', node_id=self.intent)
        except ValueError:
            pass  # ToolNode error policy differs by installed LangGraph version.
        events = (await self.store.read_agent_events())['events']
        start = next(e for e in events if e['kind'] == 'tool_start')
        error = next(e for e in events if e['kind'] == 'tool_error')
        self.assertEqual(start['run_id'], error['run_id'])
        self.assertEqual(error['data']['message'], 'local tool failed')

    async def test_cli_new_process_reads_persisted_events_without_a_model_and_json_is_complete(self):
        await invoke_agent(self.scripted_agent(), {'messages': [HumanMessage('history persists')]},
                           store=self.store, role='worker', node_id=self.intent)
        parts = urlsplit(os.environ['DREAM_TEST_PG_DSN'])
        query = dict(parse_qsl(parts.query))
        query['options'] = f'-csearch_path={self.schema},pg_catalog'
        env = dict(os.environ, DREAM_PG_DSN=urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), '')),
                   DREAM_MODEL='invalid:no-provider-must-be-called', DREAM_TRACE='0', PYTHONDONTWRITEBYTECODE='1')
        proc = await asyncio.create_subprocess_exec(sys.executable, '-B', '-m', 'dream.main', '--logs', str(self.store.exp_id),
            '--intent', str(self.intent), '--format', 'json', '--limit', '3', cwd=str(Path(__file__).resolve().parents[1]),
            env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), 20)
        self.assertEqual(proc.returncode, 0, err.decode())
        page = json.loads(out)
        self.assertTrue(page['has_more'])
        self.assertEqual(len(page['events']), 3)
        self.assertIn('history persists', out.decode())
        self.assertEqual(page['sessions'][0]['state'], 'completed')
