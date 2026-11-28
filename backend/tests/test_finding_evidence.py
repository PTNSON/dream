"""Explicit finding evidence snapshots: no provider, target or application DB."""
import asyncio
import json
import os
import tempfile
import unittest
import uuid
from unittest.mock import AsyncMock, Mock, patch

import asyncpg
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import ValidationError

from test_agent_context import ContextChatModel
from test_reporter import ScriptedChatModel, MARKDOWN
from dream import prompts, report
from dream.agent_logging import invoke_agent
from dream.agents.worker import build_worker_agent
from dream.execution import RunControl, execution_scope
from dream.recovery import TaskOwner
from dream.reporter import synthesize_finding_report
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.storage.finding_evidence import normalize_refs
from dream.tools import harden
from dream.tools.finding_evidence import make_finding_evidence_tools
from dream.tools.graph import make_worker_graph_tools
from dream.tools.reporter import make_reporter_tools


class FindingEvidenceToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_optional_typed_refs_are_forwarded_without_id_coercion(self):
        store = Mock(spec=Store)
        store.report_finding = AsyncMock(return_value=42)
        store.append_activity = AsyncMock()
        tool = next(t for t in make_worker_graph_tools(store, 10, 'worker') if t.name == 'report_finding')
        await tool.ainvoke({'title': 'issue', 'traffic_refs': [{'traffic_id': 7, 'role': 'proof'}],
                           'trace_refs': [{'activity_id': 8, 'note': 'command'}]})
        store.report_finding.assert_awaited_once_with(10, 'issue', '', '', '', '',
            traffic_refs=[{'traffic_id': 7, 'role': 'proof', 'note': ''}],
            trace_refs=[{'activity_id': 8, 'role': 'supporting', 'note': 'command'}])
        for value in (True, '7', 7.0, None):
            with self.subTest(id=value), self.assertRaises(ValidationError):
                await tool.ainvoke({'title': 'issue', 'traffic_refs': [{'traffic_id': value}]})

    async def test_normalization_rejects_invalid_refs_and_preserves_first_role_and_order(self):
        refs = normalize_refs([{'traffic_id': 2, 'role': 'proof', 'note': 'a\x00b'},
                               {'traffic_id': 2, 'role': 'baseline'}, {'traffic_id': 1}], [{'activity_id': 2}])
        self.assertEqual([(r['source_kind'], r['source_id'], r['role']) for r in refs],
                         [('traffic', 2, 'proof'), ('traffic', 1, 'supporting'), ('activity', 2, 'supporting')])
        self.assertEqual(refs[0]['note'], 'ab')
        for refs in ([{'traffic_id': True}], [{'traffic_id': 0}], [{'traffic_id': 1, 'role': 'bad'}],
                     [{'traffic_id': 1, 'note': None}], [{'traffic_id': 1, 'extra': 'typo'}],
                     [{'traffic_id': n} for n in range(1, 52)], '1'):
            with self.subTest(refs=str(refs)[:80]), self.assertRaises(ValueError):
                normalize_refs(refs)

    async def test_binding_tools_are_save_only_and_reporter_is_read_only(self):
        store = Mock(spec=Store)
        store.bind_finding_evidence = AsyncMock(return_value={'version': 1})
        store.get_finding_evidence = AsyncMock(return_value={'bindings': []})
        tools = {t.name: t for t in harden(make_finding_evidence_tools(store, writable=True))}
        with execution_scope(RunControl(wrapping_up=True)):
            self.assertEqual(await tools['bind_finding_evidence'].ainvoke({'finding_id': 1}), {'version': 1})
            self.assertEqual(await tools['get_finding_evidence'].ainvoke({'finding_id': 1}), {'bindings': []})
        reporter = {t.name: t for t in make_reporter_tools(store, 1)}
        self.assertNotIn('bind_finding_evidence', reporter)
        self.assertIn('assigned', (await reporter['get_finding_evidence'].ainvoke({'finding_id': 2}))['error'])


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set a dedicated DREAM_TEST_PG_DSN')
class FindingEvidencePostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'dream_finding_evidence_test_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'], init=_init_connection,
            min_size=2, max_size=8, server_settings={'search_path': f'"{self.schema}", pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, 'Finding evidence contract')
        await self.store.add_task_scope('url', 'https://example.test')
        target = (await self.store.campaign_target())['id']
        self.exposure = (await self.store.add_exposure(target, 'https://example.test/item', asset_type='endpoint'))['id']
        self.iid = await self.store.add_intent('original test', exposure_id=self.exposure)
        self.baseline = await self.traffic('baseline')
        self.proof = await self.traffic('proof')
        self.unrelated = await self.traffic('unrelated')
        await self.store.append_activity('worker', 'tool_use', '$ local-verification', 'ORIGINAL COMMAND OUTPUT', self.iid)
        async with self.pool.acquire() as con:
            self.activity = await con.fetchval("SELECT id FROM activity WHERE node_id=$1 AND kind='tool_use'", self.iid)

    async def traffic(self, body, store=None):
        return await (store or self.store).record_evidence('GET', 'https://example.test/item', 200,
            {'method': 'GET', 'body': body}, {'status': 200, 'body': body}, node_id=None)

    async def finding(self):
        return await self.store.report_finding(self.iid, 'confirmed issue', poc='original PoC',
            traffic_refs=[{'traffic_id': self.baseline, 'role': 'baseline'}, {'traffic_id': self.proof, 'role': 'proof'},
                          {'traffic_id': self.proof, 'role': 'supporting'}],
            trace_refs=[{'activity_id': self.activity, 'role': 'verification'}])

    async def counts(self):
        async with self.pool.acquire() as con:
            return tuple([await con.fetchval(f'SELECT count(*) FROM {table}') for table in
                ('exploration_nodes','exploration_edges',
                 'finding_evidence_snapshots','finding_evidence_bindings')]) + (
                await con.fetchval('SELECT findings_count FROM asm_exposures WHERE id=$1', self.exposure),)

    async def test_atomic_recording_preserves_order_roles_and_optional_legacy_behavior(self):
        fid = await self.finding()
        evidence = await self.store.get_finding_evidence(fid)
        self.assertEqual(evidence['version'], 1)
        self.assertEqual([b['source_id'] for b in evidence['bindings']], [self.baseline, self.proof, self.activity])
        self.assertEqual([b['role'] for b in evidence['bindings']], ['baseline','proof','verification'])
        self.assertFalse(any('content' in b for b in evidence['bindings']))
        self.assertEqual((await self.store.bind_finding_evidence(fid, [{'traffic_id': self.proof}]))['added'], 0)
        self.assertEqual((await self.store.get_finding_evidence(fid))['version'], 1)
        for refs in (None, []):
            legacy = await self.store.report_finding(self.iid, 'no binding', traffic_refs=refs)
            await self.store.record_evidence('GET', 'https://example.test/legacy', 200, {}, {}, node_id=legacy)
            self.assertEqual((await self.store.get_finding_evidence(legacy))['bindings'], [])
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.assertEqual((await self.store.get_finding_evidence(legacy))['version'], 0)

    async def test_invalid_or_foreign_source_rolls_back_the_whole_finding(self):
        other = await Store.create_task(self.pool, 'other task')
        foreign = await self.traffic('foreign', other)
        await self.store.append_activity('worker', 'thinking', '$ not-a-command', 'private', self.iid)
        async with self.pool.acquire() as con:
            thinking = await con.fetchval("SELECT id FROM activity WHERE kind='thinking'")
        for traffic, traces in (([{'traffic_id': foreign}], None), ([{'traffic_id': self.proof}], [{'activity_id': thinking}]),
                                ([{'traffic_id': 99999999}], None), ([{'traffic_id': True}], None)):
            before = await self.counts()
            with self.assertRaises(ValueError):
                await self.store.report_finding(self.iid, 'must roll back', traffic_refs=traffic, trace_refs=traces)
            self.assertEqual(await self.counts(), before)

    async def test_database_failure_after_snapshot_insert_rolls_back_everything(self):
        async with self.pool.acquire() as con:
            await con.execute("CREATE FUNCTION fail_binding() RETURNS trigger LANGUAGE plpgsql AS $$ "
                              "BEGIN RAISE EXCEPTION 'fixture binding rollback'; END $$")
            await con.execute('CREATE TRIGGER fail_binding BEFORE INSERT ON finding_evidence_bindings '
                              'FOR EACH ROW EXECUTE FUNCTION fail_binding()')
        before = await self.counts()
        with self.assertRaisesRegex(asyncpg.PostgresError, 'fixture binding rollback'):
            await self.finding()
        self.assertEqual(await self.counts(), before)

    async def test_sources_can_change_or_disappear_without_changing_bound_proof(self):
        fid = await self.finding()
        before = await self.store.finding_evidence_export(fid)
        async with self.pool.acquire() as con:
            await con.execute("UPDATE evidence SET response='{\"body\":\"changed\"}'::jsonb WHERE id=$1", self.proof)
            await con.execute("UPDATE activity SET detail='changed command output' WHERE id=$1", self.activity)
        self.assertEqual(await self.store.finding_evidence_export(fid), before)
        async with self.pool.acquire() as con:
            await con.execute('DELETE FROM evidence WHERE id=ANY($1::bigint[])', [self.baseline, self.proof])
            await con.execute('DELETE FROM activity WHERE id=$1', self.activity)
        self.assertEqual(await self.store.finding_evidence_export(fid), before)
        full = await self.store.get_finding_evidence(fid, before['bindings'][1]['id'])
        self.assertEqual(full['bindings'][0]['content']['response']['body'], 'proof')
        data = await self.store.report_data()
        self.assertEqual(data['findings'][0]['bound_evidence'], before['bindings'])
        self.assertNotIn('unrelated', json.dumps(data['findings'][0]['bound_evidence']))
        self.assertIn('ORIGINAL COMMAND OUTPUT', report.render(data, 'md'))
        self.assertIn('ORIGINAL COMMAND OUTPUT', report.render(data, 'json'))

    async def test_modified_source_gets_a_new_snapshot_and_version(self):
        fid = await self.finding()
        async with self.pool.acquire() as con:
            await con.execute("UPDATE evidence SET response='{\"body\":\"new observation\"}'::jsonb WHERE id=$1", self.proof)
        added = await self.store.bind_finding_evidence(fid, [{'traffic_id': self.proof, 'role': 'verification'}], expected_version=1)
        self.assertEqual(added, {'finding_id': fid, 'version': 2, 'added': 1})
        evidence = await self.store.finding_evidence_export(fid)
        self.assertEqual([b['position'] for b in evidence['bindings']], [0,1,2,3])
        self.assertEqual(evidence['bindings'][1]['content']['response']['body'], 'proof')
        self.assertEqual(evidence['bindings'][-1]['content']['response']['body'], 'new observation')

    async def test_concurrent_appends_are_deduplicated_and_stale_versions_rejected(self):
        fid = await self.store.report_finding(self.iid, 'append race')
        results = await asyncio.gather(*(self.store.bind_finding_evidence(fid, [{'traffic_id': self.proof}]) for _ in range(5)))
        self.assertEqual(sum(r['added'] for r in results), 1)
        self.assertEqual((await self.store.get_finding_evidence(fid))['version'], 1)
        before = await self.counts()
        with self.assertRaisesRegex(ValueError, 'changed'):
            await self.store.bind_finding_evidence(fid, [{'traffic_id': self.baseline}], expected_version=0)
        self.assertEqual(await self.counts(), before)

    async def test_concurrent_findings_with_opposite_ref_order_do_not_deadlock(self):
        ids = await asyncio.wait_for(asyncio.gather(
            self.store.report_finding(self.iid, 'forward', traffic_refs=[{'traffic_id': self.baseline}, {'traffic_id': self.proof}]),
            self.store.report_finding(self.iid, 'reverse', traffic_refs=[{'traffic_id': self.proof}, {'traffic_id': self.baseline}])
        ), 10)
        forward, reverse = [await self.store.get_finding_evidence(fid) for fid in ids]
        self.assertEqual([b['source_id'] for b in forward['bindings']], [self.baseline, self.proof])
        self.assertEqual([b['source_id'] for b in reverse['bindings']], [self.proof, self.baseline])

    async def test_paging_scope_assignment_and_fenced_store_reads(self):
        fid = await self.finding()
        first = await self.store.get_finding_evidence(fid, limit=1)
        second = await self.store.get_finding_evidence(fid, after_position=first['next_after_position'], limit=1)
        self.assertEqual([first['bindings'][0]['position'], second['bindings'][0]['position']], [0,1])
        other = await Store.create_task(self.pool, 'other')
        for op in (other.get_finding_evidence(fid), other.bind_finding_evidence(fid, [{'traffic_id': self.proof}]),
                   self.store.get_finding_evidence(self.iid)):
            with self.assertRaises(ValueError): await op
        other_finding = await self.store.report_finding(self.iid, 'different assignment')
        tools = {t.name: t for t in make_reporter_tools(self.store, other_finding)}
        result = await tools['get_finding_evidence'].ainvoke({'finding_id': fid})
        self.assertIn('assigned', result['error'])
        owned = Store(self.pool, self.store.exp_id)
        async with TaskOwner(owned, auxiliary=True):
            self.assertEqual((await owned.get_finding_evidence(fid))['version'], 1)
            self.assertEqual((await owned.finding_evidence_export(fid))['version'], 1)

    async def test_corrupt_snapshot_is_not_silently_used_in_reports(self):
        fid = await self.finding()
        data = await self.store.get_finding_evidence(fid)
        async with self.pool.acquire() as con:
            await con.execute("UPDATE finding_evidence_snapshots SET content='{\"body\":\"corrupted\"}'::jsonb WHERE id=$1",
                              data['bindings'][0]['snapshot_id'])
        for op in (self.store.get_finding_evidence(fid), self.store.finding_evidence_export(fid), self.store.report_data()):
            with self.assertRaisesRegex(ValueError, 'integrity'): await op

    async def test_real_worker_saves_inspected_refs_before_notifying_reporter(self):
        saved = []
        calls = [('traffic_get', {'evidence_id': self.proof}),
                 ('get_worker_trace', {'intent_id': self.iid, 'step_ids': [self.activity]}),
                 ('report_finding', {'title': 'scripted confirmed finding', 'poc': 'original fixture PoC',
                     'traffic_refs': [{'traffic_id': self.proof, 'role': 'proof'}],
                     'trace_refs': [{'activity_id': self.activity, 'role': 'verification'}]})]
        responses = [AIMessage(content='', tool_calls=[{'name': name, 'args': args, 'id': f'call-{n}'}])
                     for n, (name, args) in enumerate(calls)] + [AIMessage(content='Saved fixture finding.')]
        owned = Store(self.pool, self.store.exp_id)
        with tempfile.TemporaryDirectory() as temp:
            async with TaskOwner(owned) as owner:
                await owner.prepare_budget()
                with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=responses)):
                    agent = build_worker_agent(owned, self.iid, 'worker', [], temp, prompts.WORKER_SYSTEM,
                                               on_finding_recorded=lambda fid, title: saved.append(fid))
                result = await invoke_agent(agent, {'messages': [HumanMessage('Read recorded fixture evidence and save a finding.')]},
                    store=owned, role='worker', node_id=self.iid,
                    config={'configurable': {'thread_id': f'intent-{self.iid}'}, 'recursion_limit': 30}, durability='sync')
                self.assertEqual(len(saved), 1)
                self.assertEqual(len((await owned.get_finding_evidence(saved[0]))['bindings']), 2)
        self.assertTrue(any(isinstance(m, ToolMessage) and m.content == f'finding #{saved[0]} reported' for m in result['messages']))

    async def test_real_reporter_reads_preserved_snapshot_after_raw_traffic_is_deleted(self):
        fid = await self.finding()
        binding = (await self.store.get_finding_evidence(fid))['bindings'][1]['id']
        async with self.pool.acquire() as con:
            await con.execute('DELETE FROM evidence WHERE id=$1', self.proof)
        calls = [('get_finding_detail', {'finding_id': fid}),
                 ('get_finding_evidence', {'finding_id': fid, 'binding_id': binding}),
                 ('update_finding_report', {'finding_id': fid, 'report_markdown': MARKDOWN, 'evidence_version': 1})]
        model = ScriptedChatModel(responses=[AIMessage(content='', tool_calls=[{'name': name, 'args': args, 'id': f'call-{n}'}])
                for n, (name, args) in enumerate(calls)] + [AIMessage(content='Saved fixture report.')])
        with patch('dream.agents.reporter.get_model', return_value=model):
            await synthesize_finding_report(self.store, fid)
        messages = [m for m in model.seen_messages if isinstance(m, ToolMessage) and m.name == 'get_finding_evidence']
        preserved = json.loads(messages[0].content)['bindings'][0]['content']
        self.assertEqual(preserved['response']['body'], 'proof')

    async def test_task_deletion_cascades_bindings_and_snapshots(self):
        await self.finding()
        async with self.pool.acquire() as con:
            await con.execute('DELETE FROM explorations WHERE id=$1', self.store.exp_id)
            for table in ('finding_evidence_bindings','finding_evidence_snapshots'):
                self.assertEqual(await con.fetchval(f'SELECT count(*) FROM {table}'), 0)
