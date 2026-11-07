"""Goal completion and evidence-versioned reports, without provider/target access."""
import asyncio
import json
import os
import tempfile
import unittest
import uuid
from dataclasses import replace
from unittest.mock import AsyncMock, Mock, patch

import asyncpg
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from dream import report, reporter
from dream.config import CONFIG
from dream.recovery import TaskOwner
from dream.engine import engine as engine_module
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.tools.reporter import make_reporter_tools
from test_deadline import fake_store
from test_reporter import MARKDOWN, ScriptedChatModel


class GoalCompletionTests(unittest.IsolatedAsyncioTestCase):
    async def test_planner_completion_cancels_worker_and_does_not_wait_for_queued_work(self):
        store = fake_store()
        engine = engine_module.Engine(store, 'goal', lambda *_: [], workers=1)
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def worker(*args, **kwargs):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def plan(*args, **kwargs):
            await entered.wait()
            store.complete_if_goals_met.return_value = True

        intents = [{'id': 10, 'payload': {}}, {'id': 11, 'payload': {}}]
        store.claim_next.side_effect = lambda *_: intents.pop(0) if intents else None
        store.has_active_intent.return_value = True
        cfg = replace(CONFIG, proxy_enabled=False, auto_report=False, deadline_seconds=0,
                      run_timeout_seconds=0, debounce_seconds=0, heartbeat_seconds=10,
                      planner_timeout_seconds=5, stagnation_rounds=0)
        with patch.object(engine_module, 'CONFIG', cfg), patch.object(
                engine_module.agents, 'build_planner_agent', return_value=Mock(ainvoke=AsyncMock(side_effect=plan))), patch.object(
                engine_module.agents, 'build_worker_agent', return_value=Mock(ainvoke=AsyncMock(side_effect=worker))):
            await asyncio.wait_for(engine.run(), 2)
        self.assertTrue(cancelled.is_set())
        self.assertFalse(engine._work)
        self.assertEqual(len(intents), 1)
        args = store.cas_intent_state.await_args
        self.assertEqual(args.args, (10, 'running', 'stopped'))
        self.assertIn('all goals met', args.kwargs['blocked_reason'])

    async def test_existing_proofs_finish_before_planner_and_terminal_workers_never_claim(self):
        store = fake_store()
        store.complete_if_goals_met.return_value = True
        engine = engine_module.Engine(store, 'goal', lambda *_: [])
        engine._planner = Mock(ainvoke=AsyncMock())
        await engine._run_round()
        self.assertTrue(engine._stop.is_set())
        engine._planner.ainvoke.assert_not_awaited()
        store.has_active_intent.assert_not_awaited()
        store.status.return_value = 'achieved'
        store.status.side_effect = None
        other = engine_module.Engine(store, 'goal', lambda *_: [])
        await other._worker_loop('worker')
        store.claim_next.assert_not_awaited()


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set a dedicated DREAM_TEST_PG_DSN')
class GoalReportPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'dream_goal_report_test_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'], init=_init_connection,
            min_size=1, max_size=4, server_settings={'search_path': f'"{self.schema}",pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, 'goal report fixture')
        self.iid = await self.store.add_intent('work')
        self.fid = await self.store.report_finding(self.iid, 'finding', 'detail', 'high', 'PoC')
        self.eid = await self.store.record_evidence('GET', 'https://example.test/item', 200, {}, {'body': 'proof'})

    async def bind(self):
        return await self.store.bind_finding_evidence(self.fid, traffic_refs=[{'traffic_id': self.eid}])

    async def test_all_goals_required_and_terminal_status_not_overwritten(self):
        self.assertFalse(await self.store.complete_if_goals_met())  # no goals is not proof
        goal = await self.store.add_goal('prove')
        second = await self.store.add_goal('also prove')
        await self.store.prove_goal(goal, self.fid, 'fixture supports goal')
        self.assertFalse(await self.store.complete_if_goals_met())
        await self.store.prove_goal(second, self.fid, 'fixture supports second goal')
        self.assertTrue(await self.store.complete_if_goals_met())
        self.assertEqual(await self.store.status(), 'achieved')
        self.assertIsNone(await self.store.claim_next('worker'))
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'open')
        self.assertFalse(await self.store.complete_if_goals_met())
        await self.store.set_status('timeout')
        self.assertFalse(await self.store.complete_if_goals_met())
        self.assertEqual(await self.store.status(), 'timeout')

    async def test_claim_completion_race_finishes_with_no_claim_after_terminal(self):
        goal = await self.store.add_goal('prove')
        await self.store.prove_goal(goal, self.fid, 'supports')
        claimed, completed = await asyncio.gather(self.store.claim_next('worker'), self.store.complete_if_goals_met())
        self.assertTrue(completed)
        self.assertTrue(claimed is None or claimed['id'] == self.iid)
        self.assertIsNone(await self.store.claim_next('later worker'))

    async def test_owned_engine_stops_worker_but_finishes_report_and_preserves_coverage(self):
        goal = await self.store.add_goal('prove')
        queued = await self.store.add_intent('queued work')
        before = (await self.store.graph_overview())['coverage']
        started, cancelled, report_finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def worker(*args, **kwargs):
            engine._on_finding(self.iid, 'finding', self.fid)
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def plan(*args, **kwargs):
            await started.wait()
            await engine.store.prove_goal(goal, self.fid, 'fixture proves goal')

        async def write_report(store, fid):
            await cancelled.wait()
            await store.update_finding_report(fid, MARKDOWN, 0)
            report_finished.set()

        with tempfile.TemporaryDirectory() as temp:
            # DB/recorder startup on Windows can consume most of a five-second
            # outer limit. Keep all natural timers beyond the assertion window:
            # success must still come from goal completion, not timeout/heartbeat.
            cfg = replace(CONFIG, command_workdir=temp, proxy_enabled=False, auto_report=True,
                          deadline_seconds=60, run_timeout_seconds=60, planner_timeout_seconds=30,
                          debounce_seconds=0, heartbeat_seconds=60, stagnation_rounds=0)
            with patch.object(engine_module, 'CONFIG', cfg), patch.object(
                    engine_module.agents, 'build_planner_agent', return_value=Mock(ainvoke=AsyncMock(side_effect=plan))), patch.object(
                    engine_module.agents, 'build_worker_agent', return_value=Mock(ainvoke=AsyncMock(side_effect=worker))), patch.object(
                    engine_module, 'synthesize_finding_report', side_effect=write_report):
                engine = engine_module.Engine(self.store, 'goal', lambda *_: [], workers=1)
                await asyncio.wait_for(engine.run(), 15)
        self.store = Store(self.pool, self.store.exp_id)  # owner Store is intentionally fenced after release
        self.assertEqual(await self.store.status(), 'achieved')
        self.assertTrue(cancelled.is_set())
        self.assertTrue(report_finished.is_set())
        self.assertEqual((await self.store.node_detail(self.iid))['state'], 'stopped')
        self.assertEqual((await self.store.node_detail(queued))['state'], 'open')
        self.assertEqual((await self.store.graph_overview())['coverage'], before)
        self.assertEqual((await self.store.get_finding(self.fid))['report_status'], 'current')

    async def test_save_then_append_marks_old_report_stale_in_reads_and_exports(self):
        await self.store.update_finding_report(self.fid, MARKDOWN, 0)
        self.assertEqual((await self.store.get_finding(self.fid))['report_status'], 'current')
        await self.bind()
        detail = await self.store.finding_report_context(self.fid)
        self.assertEqual(detail['report_status'], 'stale')
        self.assertEqual(detail['report_evidence_version'], 0)
        self.assertEqual(detail['evidence_version'], 1)
        data = await self.store.report_data()
        finding = data['findings'][0]
        self.assertEqual(finding['report'], MARKDOWN.strip())
        self.assertTrue(finding['report_stale'])
        self.assertIn('Report needs regeneration', report.render(data))
        self.assertEqual(json.loads(report.render(data, 'json'))['findings'][0]['report_status'], 'stale')
        with self.assertRaisesRegex(ValueError, 'regenerate'):
            await self.store.update_finding_report(self.fid, 'stale overwrite', 0)
        self.assertEqual((await self.store.get_finding(self.fid))['payload']['report'], MARKDOWN.strip())
        await self.store.update_finding_report(self.fid, 'regenerated', 1)
        self.assertEqual((await self.store.get_finding(self.fid))['report_status'], 'current')
        await self.bind()  # duplicate refs do not make a report stale
        self.assertEqual((await self.store.get_finding(self.fid))['report_status'], 'current')

    async def test_resume_finishes_proven_goals_and_regenerates_stale_report_without_workers(self):
        goal = await self.store.add_goal('prove')
        await self.store.prove_goal(goal, self.fid, 'supports')
        await self.store.update_finding_report(self.fid, 'old', 0)
        await self.bind()
        with tempfile.TemporaryDirectory() as temp:
            cfg = replace(CONFIG, command_workdir=temp, auto_report=True, proxy_enabled=False)
            with patch('dream.recovery.CONFIG', cfg):
                async with TaskOwner(self.store) as owner:
                    await owner.mark_ready()
                    await owner.prepare_budget()
                self.store = Store(self.pool, self.store.exp_id)
                async def regenerate(store, fid):
                    await store.update_finding_report(fid, MARKDOWN, 1)
                with patch.object(engine_module, 'CONFIG', cfg), patch.object(
                        engine_module, 'synthesize_finding_report', side_effect=regenerate), patch.object(
                        engine_module.agents, 'build_worker_agent', side_effect=AssertionError('no worker needed')), patch.object(
                        engine_module.agents, 'build_planner_agent', side_effect=AssertionError('no planner needed')):
                    engine = engine_module.Engine(self.store, 'goal', lambda *_: [], workers=1)
                    await engine.run(resume=True)
        self.store = Store(self.pool, self.store.exp_id)
        self.assertEqual(await self.store.status(), 'achieved')
        self.assertEqual((await self.store.get_finding(self.fid))['report_status'], 'current')

    async def test_missing_versions_legacy_schema_rerun_and_strict_tool_inputs(self):
        await self.bind()
        await self.store.update_finding_report(self.fid, 'unversioned')
        self.assertEqual((await self.store.get_finding(self.fid))['report_evidence_version'], -1)
        async with self.pool.acquire() as con:
            await con.execute('UPDATE exploration_nodes SET report_evidence_version=NULL WHERE id=$1', self.fid)
            await con.execute(_SCHEMA)
        data = await self.store.report_data()
        self.assertEqual(data['findings'][0]['report_status'], 'unversioned')
        self.assertIn('Report evidence version unknown', report.render(data))
        tool = {t.name: t for t in make_reporter_tools(self.store, self.fid)}['update_finding_report']
        for bad in (True, 1.0, '1', -1, 9223372036854775808):
            with self.assertRaises(ValidationError):
                await tool.ainvoke({'finding_id': self.fid, 'report_markdown': 'bad', 'evidence_version': bad})
            with self.assertRaises(ValueError):
                await self.store.update_finding_report(self.fid, 'bad', bad)
        result = await tool.ainvoke({'finding_id': self.fid, 'report_markdown': 'stale', 'evidence_version': 0})
        self.assertIn('[rejected]', result)
        self.assertEqual((await self.store.get_finding(self.fid))['payload']['report'], 'unversioned')

    async def test_concurrent_binding_and_report_save_cannot_certify_old_version(self):
        await self.store.update_finding_report(self.fid, 'original', 0)
        results = await asyncio.gather(self.bind(), self.store.update_finding_report(self.fid, 'racing save', 0),
                                       return_exceptions=True)
        self.assertIsInstance(results[0], dict)
        self.assertTrue(results[1] is True or isinstance(results[1], ValueError))
        finding = await self.store.get_finding(self.fid)
        self.assertEqual(finding['evidence_version'], 1)
        self.assertEqual(finding['report_evidence_version'], 0)
        self.assertEqual(finding['report_status'], 'stale')

    async def test_scripted_reporter_recovers_from_evidence_conflict_by_rereading(self):
        calls = [
            ('get_finding_detail', {'finding_id': self.fid}),
            ('update_finding_report', {'finding_id': self.fid, 'report_markdown': 'old draft', 'evidence_version': 0}),
            ('get_finding_detail', {'finding_id': self.fid}),
            ('get_finding_evidence', {'finding_id': self.fid}),
            ('update_finding_report', {'finding_id': self.fid, 'report_markdown': MARKDOWN, 'evidence_version': 1}),
        ]
        model = ScriptedChatModel(responses=[AIMessage(content='', tool_calls=[{
            'name': name, 'args': args, 'id': f'call-{n}'}]) for n, (name, args) in enumerate(calls)]
            + [AIMessage(content='Saved.')])
        original = self.store.update_finding_report
        async def change_before_first_save(fid, markdown, version=None):
            if markdown == 'old draft':
                await self.bind()
            return await original(fid, markdown, version)
        with patch.object(self.store, 'update_finding_report', side_effect=change_before_first_save), patch(
                'dream.agents.reporter.get_model', return_value=model):
            self.assertEqual(await reporter.synthesize_finding_report(self.store, self.fid), MARKDOWN.strip())
        self.assertIn('reread the evidence and regenerate', str(model.seen_messages))
        self.assertEqual((await self.store.get_finding(self.fid))['report_status'], 'current')

    async def test_reporter_does_not_claim_success_for_unversioned_save_or_later_binding(self):
        await self.bind()
        model = ScriptedChatModel(responses=[AIMessage(content='', tool_calls=[{
            'name': 'update_finding_report', 'args': {'finding_id': self.fid, 'report_markdown': MARKDOWN}, 'id': 'save'}]),
            AIMessage(content='Saved.')])
        with patch('dream.agents.reporter.get_model', return_value=model):
            with self.assertRaisesRegex(RuntimeError, 'not based on current evidence'):
                await reporter.synthesize_finding_report(self.store, self.fid)
        self.assertEqual((await self.store.get_finding(self.fid))['report_status'], 'unversioned')
        # A valid save can become stale before the agent returns; do not claim success.
        async def save_then_change(*args, **kwargs):
            await self.store.update_finding_report(self.fid, 'was current', 1)
            extra = await self.store.record_evidence('GET', 'https://example.test/extra', 200, {}, {})
            await self.store.bind_finding_evidence(self.fid, traffic_refs=[{'traffic_id': extra}])
            from langchain_core.messages import ToolMessage
            return {'messages': [ToolMessage(content=f'report saved for finding #{self.fid}',
                                            name='update_finding_report', tool_call_id='saved')]}
        with patch.object(reporter, 'build_reporter_agent', return_value=Mock(ainvoke=AsyncMock(side_effect=save_then_change))):
            with self.assertRaisesRegex(RuntimeError, 'not based on current evidence'):
                await reporter.synthesize_finding_report(self.store, self.fid)
