"""Retest verdict contracts using scripted models, recorded callbacks and isolated PG."""
import asyncio
from dataclasses import replace
import json
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch

import asyncpg
import httpx
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from test_agent_context import ContextChatModel
from dream.config import CONFIG
from dream.engine.engine import Engine
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.storage.retest import _observation
from dream import report


class RetestModel(ContextChatModel):
    mode: str = 'fixed'
    phase: int = 0

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        phase = self.phase
        self.phase += 1
        if self.mode == 'no_verdict':
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content='No verification performed.'))])
        if phase < 4:
            name, args = [('get_retest_context', {}),
                          ('WebRequest', {'url': 'https://example.test/control'}),
                          ('WebRequest', {'url': 'https://example.test/probe'}),
                          ('get_retest_observations', {})][phase]
        elif phase == 4:
            results = json.loads(messages[-1].content)['observations']
            name = 'conclude_retest'
            args = {'conclusion': 'reproducible' if self.mode == 'reproducible' else 'fixed',
                    'detail': 'Local scripted comparison of the original trigger and working control.',
                    'test_event_id': results[-1]['id'], 'control_event_id': results[0]['id'],
                    'authentication': 'verified' if self.mode == 'lost_auth' else 'not_required',
                    'prerequisites_verified': True, 'issue_observed': self.mode == 'reproducible'}
            if self.mode == 'lost_auth':
                args['auth_event_id'] = results[0]['id']
        elif phase == 5 and self.mode in ('unreachable', 'lost_auth', 'server_error'):
            assert '[rejected]' in messages[-1].content
            name, args = 'conclude_retest', {'conclusion': 'cannot_confirm', 'detail': 'Target/authentication/prerequisites unavailable.'}
        else:
            if self.mode == 'error_after_save':
                raise RuntimeError('scripted model error after staged verdict')
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content='Local retest finished.'))])
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content='', tool_calls=[
            {'name': name, 'args': args, 'id': f'local-call-{phase}'}]))])

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        if self.mode == 'timeout_after_save' and self.phase >= 5:
            await asyncio.Event().wait()
        return self._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


class RetestObservationTests(unittest.TestCase):
    def test_failed_and_unrelated_tool_outputs_are_not_proof(self):
        for name, output in [('http_request', {'error': 'timeout'}), ('http_request', {'blocked': True}),
                             ('http_request', {'status': True}), ('read_file', {'status': 200}),
                             ('run_command', {'exit_code': 0, 'timed_out': True})]:
            with self.subTest(tool=name, output=output):
                observation = _observation({'id': 1, 'name': name, 'input': {}, 'data': {'output': output}})
                self.assertFalse(observation['usable'])

    def test_background_command_counts_only_once_it_exited(self):
        for name, output, usable, normal in [
                ('TaskOutput', {'status': 'exited', 'exit_code': 0}, True, True),
                ('TaskStop', {'status': 'exited', 'exit_code': 2}, True, False),
                ('TaskOutput', {'status': 'running', 'exit_code': None}, False, False),
                ('TaskStop', {'status': 'killed', 'exit_code': -9}, False, False),
                ('TaskOutput', {'tasks': []}, False, False)]:
            with self.subTest(tool=name, output=output):
                observation = _observation({'id': 1, 'name': name, 'input': {}, 'data': {'output': output}})
                self.assertEqual((observation['usable'], observation['normal_control']), (usable, normal))


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set a dedicated DREAM_TEST_PG_DSN')
class RetestPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'dream_retest_test_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'], init=_init_connection,
            min_size=2, max_size=6, server_settings={'search_path': f'"{self.schema}", pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, 'Local retest contract')
        await self.store.add_task_scope('root_domain', 'example.test')
        self.iid = await self.store.add_intent('original issue')
        self.fid = await self.store.report_finding(self.iid, 'original issue', poc='original trigger')

    async def session(self, store=None, finding_id=None):
        return await (store or self.store).start_agent_session('retester', finding_id or self.fid)

    async def event(self, sid, output, *, name='http_request', store=None):
        store = store or self.store
        call = uuid.uuid4().hex
        await store.append_agent_event(sid, 'tool_start', call, None, name, {'input': {'url': 'https://example.test/probe'}})
        return await store.append_agent_event(sid, 'tool_end', call, None, name, {'output': output})

    async def fixed(self, sid, **overrides):
        args = {'session_id': sid, 'test_event_id': await self.event(sid, {'status': 403}),
                'control_event_id': await self.event(sid, {'status': 200}), 'authentication': 'not_required',
                'prerequisites_verified': True, 'issue_observed': False}
        args.update(overrides)
        return await self.store.add_retest(self.fid, 'fixed', 'Local test and normal control compared.', **args)

    async def finish(self, sid, state='completed', reason=''):
        await self.store.finish_agent_session(sid, state, True, {})
        return await self.store.finalize_retest(self.fid, sid, reason)

    async def test_fixed_is_staged_until_successful_completion_and_finalization_is_idempotent(self):
        sid = await self.session()
        rid = await self.fixed(sid)
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'confirmed')
        pending = (await self.store.list_retests(self.fid))[0]
        self.assertEqual(pending['conclusion'], 'cannot_confirm')
        self.assertFalse(pending['finalized'])
        self.assertIn('pending finalization', report.render(await self.store.report_data(), 'md'))
        self.assertEqual(await self.finish(sid), rid)
        self.assertEqual(await self.store.finalize_retest(self.fid, sid), rid)
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'dismissed')
        self.assertEqual((await self.store.list_retests(self.fid))[0]['conclusion'], 'fixed')
        markdown = report.render(await self.store.report_data(), 'md')
        self.assertIn(f'Session #{sid}', markdown)
        self.assertIn('control event #', markdown)

    async def test_reproduced_issue_reopens_a_previously_fixed_finding(self):
        sid = await self.session()
        await self.fixed(sid)
        await self.finish(sid)
        sid = await self.session()
        event = await self.event(sid, {'status': 200, 'body': 'original issue observed'})
        await self.store.add_retest(self.fid, 'reproducible', 'Fresh original issue observed.',
                                   session_id=sid, test_event_id=event, issue_observed=True)
        await self.finish(sid)
        finding = await self.store.get_finding(self.fid)
        self.assertEqual(finding['state'], 'confirmed')
        self.assertNotIn('fixed', finding['payload'])
        self.assertEqual(len(await self.store.list_retests(self.fid)), 2)

    async def test_no_probe_missing_auth_and_failed_controls_cannot_close_a_finding(self):
        for control in ({'status': 401}, {'status': 403}, {'status': 429}, {'status': 503}, {'error': 'timeout'}):
            sid = await self.session()
            event = await self.event(sid, control)
            with self.assertRaises(ValueError):
                await self.fixed(sid, control_event_id=event)
        sid = await self.session()
        with self.assertRaises(ValueError):
            await self.fixed(sid, authentication='verified')
        with self.assertRaises(ValueError):
            await self.fixed(sid, prerequisites_verified=False)
        with self.assertRaises(ValueError):
            await self.store.add_retest(self.fid, 'fixed', 'No actual test.')
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'confirmed')
        self.assertEqual(await self.store.list_retests(self.fid), [])

    async def test_old_or_foreign_evidence_and_invalid_ids_are_rejected(self):
        old = await self.session()
        event = await self.event(old, {'status': 200})
        sid = await self.session()
        with self.assertRaises(ValueError):
            await self.fixed(sid, test_event_id=event)
        other = await Store.create_task(self.pool, 'foreign task')
        foreign_finding = await other.report_finding(0, 'foreign finding')
        for op in (other.list_retests(self.fid), other.add_retest(self.fid, 'cannot_confirm', 'foreign write'),
                   self.store.add_retest(foreign_finding, 'cannot_confirm', 'foreign write')):
            with self.assertRaises(ValueError):
                await op
        with self.assertRaises(ValueError):
            await self.fixed(sid, test_event_id=True)
        self.assertEqual(await self.store.list_retests(self.fid), [])

    async def test_only_one_conclusion_is_saved_per_session(self):
        sid = await self.session()
        results = await asyncio.gather(*(self.store.add_retest(self.fid, 'cannot_confirm', 'No working auth.', session_id=sid)
                                        for _ in range(2)), return_exceptions=True)
        self.assertEqual(sum(isinstance(r, int) for r in results), 1)
        self.assertEqual(sum(isinstance(r, ValueError) for r in results), 1)

    async def test_interrupted_staged_fixed_never_changes_finding_state(self):
        sid = await self.session()
        await self.fixed(sid)
        await self.finish(sid, 'interrupted', 'Target timed out.')
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'confirmed')
        result = (await self.store.list_retests(self.fid))[0]
        self.assertEqual(result['conclusion'], 'cannot_confirm')
        self.assertIn('timed out', result['detail'])
        self.assertEqual(result['verification']['requested_conclusion'], 'fixed')

    async def test_verified_auth_requires_a_real_successful_identity_result(self):
        sid = await self.session()
        auth = await self.event(sid, {'status': 401})
        with self.assertRaises(ValueError):
            await self.fixed(sid, authentication='verified', auth_event_id=auth)
        auth = await self.event(sid, {'status': 200, 'body': 'expected user and role'})
        await self.fixed(sid, authentication='verified', auth_event_id=auth)
        await self.finish(sid)
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'dismissed')

    async def test_verdict_and_finding_state_roll_back_together(self):
        sid = await self.session()
        await self.fixed(sid)
        await self.store.finish_agent_session(sid, 'completed', True, {})
        async with self.pool.acquire() as con:
            await con.execute("CREATE FUNCTION fail_retest() RETURNS trigger LANGUAGE plpgsql AS $$ "
                              "BEGIN RAISE EXCEPTION 'fixture rollback'; END $$")
            await con.execute('CREATE TRIGGER fail_retest BEFORE UPDATE ON exploration_nodes '
                              'FOR EACH ROW EXECUTE FUNCTION fail_retest()')
        with self.assertRaisesRegex(asyncpg.PostgresError, 'fixture rollback'):
            await self.store.finalize_retest(self.fid, sid)
        result = (await self.store.list_retests(self.fid))[0]
        self.assertEqual(result['conclusion'], 'cannot_confirm')
        self.assertFalse(result['finalized'])
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'confirmed')
        async with self.pool.acquire() as con:
            await con.execute('DROP TRIGGER fail_retest ON exploration_nodes')
        await self.store.finalize_retest(self.fid, sid)
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'dismissed')

    async def run_engine(self, mode):
        client = httpx.AsyncClient
        def response(request):
            if mode == 'unreachable':
                raise httpx.ConnectError('local fixture target unavailable', request=request)
            status = 200 if request.url.path == '/control' else 403
            if mode == 'reproducible': status = 200
            if mode == 'lost_auth': status = 401
            if mode == 'server_error': status = 503
            return httpx.Response(status, text='local fixture response')
        def factory(**kwargs):
            return client(**kwargs, transport=httpx.MockTransport(response))
        with tempfile.TemporaryDirectory() as temp:
            cfg = replace(CONFIG, proxy_enabled=False, command_enabled=False, websearch_enabled=False,
                          command_workdir=temp, run_timeout_seconds=8 if mode == 'timeout_after_save' else 15, max_turns=40)
            engine = Engine(Store(self.pool, self.store.exp_id), '', lambda *_: [])
            with patch('dream.engine.engine.CONFIG', cfg), patch('dream.tools.web.CONFIG', cfg), \
                    patch('dream.tools.shell.CONFIG', cfg), patch('dream.tools.web.proxy_httpx', return_value=(None, None)), \
                    patch('dream.tools.web.httpx.AsyncClient', side_effect=factory), \
                    patch('dream.agents.retester.get_model', return_value=RetestModel(responses=[], mode=mode)):
                return await engine.retest(self.fid)

    async def test_real_agent_fixed_and_reproducible_use_actual_callback_result_ids(self):
        results = await self.run_engine('fixed')
        self.assertEqual(results[0]['conclusion'], 'fixed')
        self.assertIsNotNone(results[0]['verification']['control_event_id'])
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'dismissed')
        results = await self.run_engine('reproducible')
        self.assertEqual(results[0]['conclusion'], 'reproducible')
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'confirmed')

    async def test_real_agent_unreachable_auth_lost_and_server_errors_are_inconclusive(self):
        for mode in ('unreachable', 'lost_auth', 'server_error'):
            with self.subTest(mode=mode):
                results = await self.run_engine(mode)
                self.assertEqual(results[0]['conclusion'], 'cannot_confirm')
                self.assertEqual((await self.store.get_finding(self.fid))['state'], 'confirmed')

    async def test_real_agent_timeout_or_error_after_save_does_not_apply_fixed(self):
        for mode in ('timeout_after_save', 'error_after_save'):
            with self.subTest(mode=mode):
                results = await self.run_engine(mode)
                self.assertEqual(results[0]['conclusion'], 'cannot_confirm')
                self.assertTrue(results[0]['finalized'])
                self.assertEqual(results[0]['verification']['requested_conclusion'], 'fixed')
                self.assertEqual((await self.store.get_finding(self.fid))['state'], 'confirmed')

    async def test_retest_without_saved_verdict_is_explicitly_inconclusive(self):
        result = (await self.run_engine('no_verdict'))[0]
        self.assertEqual(result['conclusion'], 'cannot_confirm')
        self.assertIn('without saving', result['detail'])

    async def test_cancelling_the_engine_does_not_apply_a_staged_fix(self):
        task = asyncio.create_task(self.run_engine('timeout_after_save'))
        try:
            async with asyncio.timeout(10):
                while not await self.store.list_retests(self.fid):
                    await asyncio.sleep(0.03)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        result = (await self.store.list_retests(self.fid))[0]
        self.assertEqual(result['verification']['requested_conclusion'], 'fixed')
        self.assertEqual(result['conclusion'], 'cannot_confirm')
        self.assertTrue(result['finalized'])
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'confirmed')

    async def test_missing_session_history_records_one_inconclusive_result(self):
        with patch.object(Store, 'start_agent_session', side_effect=RuntimeError('fixture logging unavailable')):
            result = await self.run_engine('no_verdict')
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['conclusion'], 'cannot_confirm')
        self.assertIsNone(result[0]['session_id'])
        self.assertEqual((await self.store.get_finding(self.fid))['state'], 'confirmed')
