"""End-to-end registry API/runtime/trigger tests with isolated PG and local MCP."""
import asyncio
from contextlib import AsyncExitStack
from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch, Mock, AsyncMock

import asyncpg
import httpx
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import ValidationError

from dream.registry import Registry, AgentInput, AgentConfig, PromptInput, BindingsInput, ProfileInput, MCPInput, TriggerInput, BUILTINS
from dream.agent_runtime import RuntimeAgent, candidate_tools, seed_catalog, BASE_TOOL_NAMES
from dream import llm, registry_jobs
from dream.conversations import create_conversation, run_conversation
from dream.agents.worker import build_worker_agent
from dream.config import CONFIG
from dream.recovery import TaskOwner
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.mcp_runtime import discover, attach
from test_reporter import ScriptedChatModel, MARKDOWN

FIXTURE = Path(__file__).parent / 'fixtures/registry_mcp.py'


class RegistryValidationTests(unittest.TestCase):
    def test_strict_config_keys_credentials_and_transport_inputs(self):
        for data in ({'key':'../bad','name':'bad'}, {'key':'good','name':''}):
            with self.assertRaises(ValidationError): AgentInput(**data)
        for value in ('sk-not-an-env-key', 'ENV\nHEADER'):
            with self.assertRaises(ValidationError): ProfileInput(key='x',name='x',model='openai:test',api_key_env=value)
        for value in ('https://user:pass@example.test', 'https://example.test?api_key=x', 'file:///tmp/x'):
            with self.assertRaises(ValidationError): ProfileInput(key='x',name='x',model='openai:test',base_url=value)
        with self.assertRaises(ValidationError):
            AgentConfig(name='test',max_parallel=True)

    def test_profile_credentials_resolved_at_runtime_and_cache_revisions(self):
        profile = ProfileInput(key='fixture',name='Fixture',model='openai:fixture',base_url='http://127.0.0.1:1',api_key_env='DREAM_PROFILE_FIXTURE').model_dump()
        profile['revision'] = 1
        llm._profile_models.clear()
        with patch.dict(os.environ, {'DREAM_PROFILE_FIXTURE':'local-fixture-value'}), patch.object(llm,'init_chat_model',return_value=object()) as init:
            llm.get_profile_model(profile)
            llm.get_profile_model(profile)
            self.assertEqual(init.call_count,1)
            self.assertEqual(init.call_args.kwargs['api_key'],'local-fixture-value')
            profile['revision'] = 2
            llm.get_profile_model(profile)
            self.assertEqual(init.call_count,2)
        llm._profile_models.clear()


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set a dedicated DREAM_TEST_PG_DSN')
class RegistryPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def test_planner_completion_upgrade_preserves_custom_text_and_revisions(self):
        from dream.prompts.planner import COMPLETION_RULE, LEGACY_COMPLETION_RULE
        current = await self.reg.get('planner')
        old = current['prompt'].replace(COMPLETION_RULE, LEGACY_COMPLETION_RULE)
        edited = 'Operator-specific planning guidance.\n' + old
        await self.reg.save_prompt('planner', PromptInput(body=edited, expected_revision=current['prompt_revision']))
        # API startup and worker processes can seed concurrently after an upgrade.
        await asyncio.gather(*(self.reg.seed() for _ in range(3)))
        updated = await self.reg.get('planner')
        self.assertEqual(updated['prompt'], 'Operator-specific planning guidance.\n' + current['prompt'])
        self.assertEqual(updated['prompt_revision'], current['prompt_revision'] + 2)
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval(
                "SELECT body FROM registry_prompts WHERE agent_key='planner' AND revision=$1",
                current['prompt_revision'] + 1), edited)
        await self.reg.seed()
        self.assertEqual((await self.reg.get('planner'))['prompt_revision'], updated['prompt_revision'])

    async def test_planner_completion_upgrade_keeps_other_custom_prompts(self):
        current = await self.reg.get('planner')
        custom = 'Use my custom objective acceptance process.'
        await self.reg.save_prompt('planner', PromptInput(body=custom, expected_revision=current['prompt_revision']))
        await self.reg.seed()
        updated = await self.reg.get('planner')
        self.assertEqual(updated['prompt'], custom)
        self.assertEqual(updated['prompt_revision'], current['prompt_revision'] + 1)

    async def test_zero_budgets_migrate_without_resetting_existing_configuration(self):
        async with self.pool.acquire() as con:
            # Emulate a released positive-only schema and an operator's old values.
            await con.execute('UPDATE registry_agents SET max_turns=32,run_seconds=120')
            await con.execute('ALTER TABLE registry_agents DROP CONSTRAINT registry_agents_max_turns_check')
            await con.execute('ALTER TABLE registry_agents ADD CONSTRAINT registry_agents_max_turns_check CHECK (max_turns BETWEEN 1 AND 1000)')
            await con.execute('ALTER TABLE registry_agents DROP CONSTRAINT registry_agents_run_seconds_check')
            await con.execute('ALTER TABLE registry_agents ADD CONSTRAINT registry_agents_run_seconds_check CHECK (run_seconds BETWEEN 1 AND 86400)')
            await con.execute(_SCHEMA)
            self.assertEqual(await con.fetchval("SELECT run_seconds FROM registry_agents WHERE key='planner'"), 120)
            await con.execute("UPDATE registry_agents SET max_turns=0,run_seconds=0 WHERE key='planner'")
            await con.execute(_SCHEMA)
        planner = await self.reg.get('planner')
        self.assertEqual((planner['max_turns'], planner['run_seconds']), (0, 0))

    async def asyncSetUp(self):
        self.schema = 'dream_registry_test_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'],init=_init_connection,min_size=2,max_size=10,
            server_settings={'search_path':f'"{self.schema}",pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cfg = replace(CONFIG, command_workdir=self.temp.name, skills_dir=str(Path(__file__).parents[1]/'skills'))
        self.stack = AsyncExitStack()
        await self.stack.__aenter__()
        self.addAsyncCleanup(self.stack.aclose)
        for module in ('dream.agent_runtime','dream.registry','dream.conversations','dream.recovery'):
            self.stack.enter_context(patch(module+'.CONFIG',self.cfg))
        self.reg = Registry(self.pool)
        await self.reg.seed()
        await seed_catalog(self.pool)
        self.store = await Store.create_task(self.pool,'registry fixture')
        self.agent = await self.reg.create(AgentInput(key='specialist',name='API specialist',description='fixture'))

    async def test_seed_preserves_prompt_history_visibility_and_config(self):
        old = await self.reg.get('worker')
        await self.reg.save_prompt('worker',PromptInput(body='Edited worker body',expected_revision=old['prompt_revision']))
        await self.reg.bindings('worker',BindingsInput(tools=['record_fact']))
        await self.reg.seed()
        await seed_catalog(self.pool)
        new = await self.reg.get('worker')
        self.assertEqual(new['prompt'],'Edited worker body')
        self.assertEqual(new['tools'],['record_fact'])
        self.assertEqual(new['prompt_revision'],2)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.assertEqual((await self.reg.get('worker'))['prompt_revision'],2)
        async with self.pool.acquire() as con:
            await con.execute("DELETE FROM registry_triggers WHERE agent_key='reporter'")
        await self.reg.seed()
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT count(*) FROM registry_triggers WHERE agent_key='reporter'"),0)

    async def test_unlimited_builtin_migration_runs_once(self):
        async with self.pool.acquire() as con:
            await con.execute("DELETE FROM registry_seed_flags WHERE key='unlimited-run-default-v1'")
            await con.execute("UPDATE registry_agents SET run_seconds=120,max_turns=32 WHERE builtin")
        await self.reg.seed()
        worker=await self.reg.get('worker')
        self.assertEqual((worker['run_seconds'],worker['max_turns']),(0,0))
        async with self.pool.acquire() as con:
            await con.execute("UPDATE registry_agents SET run_seconds=300,max_turns=40 WHERE key='worker'")
        await self.reg.seed()
        worker=await self.reg.get('worker')
        self.assertEqual((worker['run_seconds'],worker['max_turns']),(300,40))

    async def test_new_code_tool_keeps_default_binding_but_ui_removal_stays_removed(self):
        from langchain_core.tools import StructuredTool
        called = []
        async def local_plugin():
            """Local fixture plugin."""
            called.append(True)
            return 'plugin ran'
        plugin = StructuredTool.from_function(coroutine=local_plugin,name='local_plugin')
        iid = await self.store.add_intent('plugin')
        model = ScriptedChatModel(responses=[AIMessage(content='',tool_calls=[{'name':'local_plugin','args':{},'id':'plugin'}]),AIMessage(content='Done.')])
        with patch('dream.agents.worker.get_model',return_value=model):
            graph = build_worker_agent(self.store,iid,'worker',[plugin],self.temp.name,BUILTINS['worker'])
            await graph.ainvoke({'messages':[HumanMessage('Use plugin')]},config={'configurable':{'thread_id':'plugin'}})
        self.assertEqual(called,[True])
        await self.reg.bindings('worker',BindingsInput(tools=['record_fact']))
        model = ScriptedChatModel(responses=[AIMessage(content='No plugin.')])
        with patch('dream.agents.worker.get_model',return_value=model):
            graph = build_worker_agent(self.store,iid,'worker',[plugin],self.temp.name,BUILTINS['worker'])
            await graph.ainvoke({'messages':[HumanMessage('Continue')]},config={'configurable':{'thread_id':'plugin'}})
        self.assertEqual([t for t in model.bound_tools if t not in BASE_TOOL_NAMES],['record_fact'])

    async def test_concurrent_prompt_edit_detects_conflict_and_builtin_delete_is_rejected(self):
        results = await asyncio.gather(*[self.reg.save_prompt('specialist',PromptInput(body=body,expected_revision=1)) for body in ('First edit','Second edit')],return_exceptions=True)
        self.assertEqual(sum(isinstance(x,ValueError) for x in results),1)
        self.assertEqual((await self.reg.get('specialist'))['prompt_revision'],2)
        with self.assertRaises(ValueError): await self.reg.delete('worker')
        await self.reg.delete('specialist')
        with self.assertRaises(ValueError): await self.reg.get('specialist')

    async def test_capabilities_reject_invalid_bindings_and_skills_are_effective(self):
        with self.assertRaises(ValueError): await self.reg.bindings('reporter',BindingsInput(tools=['run_command']))
        with self.assertRaises(ValueError): await self.reg.bindings('specialist',BindingsInput(skills=['not-installed']))
        await self.reg.bindings('specialist',BindingsInput(skills=['api-recon']))
        model = ScriptedChatModel(responses=[AIMessage(content='',tool_calls=[{'name':'skill','args':{},'id':'skill'}]),AIMessage(content='Listed.')])
        c = await create_conversation(self.pool,'specialist','skills')
        with patch('dream.conversations.get_model',return_value=model):
            await run_conversation(self.pool,c['id'],'List skills')
        self.assertEqual([t for t in model.bound_tools if t not in BASE_TOOL_NAMES],['skill'])
        self.assertIn('api-recon',str(model.seen_messages))

    async def test_selected_profile_and_prompt_drive_real_worker_preserving_mandate(self):
        await self.reg.profile(ProfileInput(key='selected',name='Selected',model='openai:fixture'))
        await self.reg.configure('worker',AgentConfig(name='Worker',profile_key='selected'))
        await self.reg.save_prompt('worker',PromptInput(body='Special worker instructions',expected_revision=1))
        await self.reg.bindings('worker',BindingsInput(tools=['record_fact']))
        iid = await self.store.add_intent('mandate')
        model = ScriptedChatModel(responses=[AIMessage(content='',tool_calls=[{'name':'record_fact','args':{'summary':'profile selected'},'id':'fact'}]),AIMessage(content='Done.')])
        base = Mock(side_effect=ValueError('global model deliberately unset'))
        with patch('dream.agents.worker.get_model',base),patch('dream.agent_runtime.get_profile_model',return_value=model) as profile:
            graph = build_worker_agent(self.store,iid,'worker',[],self.temp.name,BUILTINS['worker']+'\nPINNED mandate: mandate')
            await graph.ainvoke({'messages':[HumanMessage('Execute')]},config={'configurable':{'thread_id':'test-worker'}})
        self.assertEqual(profile.call_args.args[0]['key'],'selected')
        self.assertEqual([t for t in model.bound_tools if t not in BASE_TOOL_NAMES],['record_fact'])
        self.assertIn('Special worker instructions',str(model.seen_messages))
        self.assertIn('PINNED mandate: mandate',str(model.seen_messages))
        self.assertEqual(len(await self.store.list_facts()),1)

    async def test_planner_prompt_edit_keeps_goal_and_literal_json_braces(self):
        from dream.agents.planner import build_planner_agent
        for revision, body in [(1,'Plan {goal}. Example: {{"kind":"intent"}}'),
                               (2,'Plan {goal}. Example: {"kind":"intent"}')]:
            await self.reg.save_prompt('planner',PromptInput(body=body,expected_revision=revision))
            model = ScriptedChatModel(responses=[AIMessage(content='Reviewed.')])
            with patch('dream.agents.planner.get_model',return_value=model):
                agent = build_planner_agent(self.store,BUILTINS['planner'].format(goal='registry fixture'),self.temp.name)
                await agent.ainvoke({'messages':[HumanMessage('Review')]})
            self.assertIn('Plan registry fixture. Example: {"kind":"intent"}',str(model.seen_messages))

    async def test_custom_conversation_persists_history_across_invocations_and_events_are_scoped(self):
        c = await create_conversation(self.pool,'specialist','conversation')
        first = ScriptedChatModel(responses=[AIMessage(content='first reply')])
        with patch('dream.conversations.get_model',return_value=first):
            await run_conversation(self.pool,c['id'],'first question')
        second = ScriptedChatModel(responses=[AIMessage(content='second reply')])
        with patch('dream.conversations.get_model',return_value=second):
            result = await run_conversation(self.pool,c['id'],'second question')
        self.assertEqual(result['message'],'second reply')
        self.assertIn('first question',str(second.seen_messages))
        self.assertIn('first reply',str(second.seen_messages))
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval('SELECT count(*) FROM agent_sessions WHERE phase=$1',f"conversation:{c['id']}"),2)
            self.assertTrue(await con.fetchval('SELECT conversation_only FROM explorations WHERE id=$1',c['exploration_id']))

    async def test_disabled_agent_does_not_invoke_model_and_conversation_cancel_is_persisted(self):
        await self.reg.configure('specialist',AgentConfig(name='Disabled',enabled=False))
        with self.assertRaises(ValueError): await create_conversation(self.pool,'specialist','no run')
        await self.reg.configure('specialist',AgentConfig(name='Enabled'))
        c = await create_conversation(self.pool,'specialist','cancel')
        started = asyncio.Event()
        async def hang(*args,**kwargs):
            started.set()
            await asyncio.Event().wait()
        with patch('dream.conversations.invoke_agent',side_effect=hang),patch('dream.conversations.get_model',return_value=ScriptedChatModel(responses=[])):
            run = asyncio.create_task(run_conversation(self.pool,c['id'],'wait'))
            await asyncio.wait_for(started.wait(),5)
            run.cancel()
            with self.assertRaises(asyncio.CancelledError): await run
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval('SELECT state FROM registry_conversations WHERE id=$1',c['id']),'interrupted')

    async def test_trigger_event_rollback_filters_and_dedup(self):
        await self.reg.trigger('specialist',TriggerInput(event='finding.created',message='Review',filters={'severity':['high']}))
        await self.store.report_finding(0,'low',severity='low')
        high = await self.store.report_finding(0,'high',severity='high')
        async with self.pool.acquire() as con:
            tx = con.transaction()
            await tx.start()
            await con.execute("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'finding','confirmed','{\"title\":\"rolled back\",\"severity\":\"high\"}')",self.store.exp_id)
            await tx.rollback()
        await registry_jobs.enqueue(self.pool)
        await registry_jobs.enqueue(self.pool)
        async with self.pool.acquire() as con:
            rows = await con.fetch('SELECT e.data FROM registry_jobs j JOIN registry_events e ON e.id=j.event_id')
        self.assertEqual([r['data']['finding_id'] for r in rows],[high])

    async def test_trigger_executes_real_custom_agent_with_parallel_limit_and_no_auto_replay(self):
        await self.reg.trigger('specialist',TriggerInput(event='finding.created',message='Review finding'))
        for n in range(2): await self.store.report_finding(0,f'finding {n}')
        await registry_jobs.enqueue(self.pool)
        owned = Store(self.pool,self.store.exp_id)
        async with TaskOwner(owned,auxiliary=True):
            job = await registry_jobs.claim(owned)
            self.assertIsNone(await registry_jobs.claim(owned))
            model = ScriptedChatModel(responses=[AIMessage(content='Reviewed trigger.')])
            with patch('dream.conversations.get_model',return_value=model):
                await registry_jobs.run_job(owned,job)
            pending = await registry_jobs.claim(owned)
            self.assertIsNotNone(pending)
        fresh = Store(self.pool,self.store.exp_id)
        async with TaskOwner(fresh,auxiliary=True):
            self.assertIsNone(await registry_jobs.claim(fresh))
        async with self.pool.acquire() as con:
            states = await con.fetch('SELECT state FROM registry_jobs ORDER BY id')
        self.assertEqual([r['state'] for r in states],['completed','interrupted'])
        self.assertIn('finding_id',str(model.seen_messages))

    async def test_service_recovers_orphan_conversation_without_interrupting_live_owner(self):
        c = await create_conversation(self.pool,'specialist','recovery',self.store.exp_id)
        async with self.pool.acquire() as con:
            await con.execute("UPDATE registry_conversations SET state='running' WHERE id=$1",c['id'])
        owned = Store(self.pool,self.store.exp_id)
        async with TaskOwner(owned,auxiliary=True):
            await registry_jobs.service_once(self.pool)
            async with self.pool.acquire() as con:
                self.assertEqual(await con.fetchval('SELECT state FROM registry_conversations WHERE id=$1',c['id']),'running')
        await registry_jobs.service_once(self.pool)
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval('SELECT state FROM registry_conversations WHERE id=$1',c['id']),'interrupted')

    async def test_reporter_trigger_writes_versioned_report_using_recorded_evidence(self):
        await self.reg.trigger('reporter',TriggerInput(event='finding.created',message='Document'))
        fid = await self.store.report_finding(0,'trigger finding')
        await registry_jobs.enqueue(self.pool)
        owned = Store(self.pool,self.store.exp_id)
        model = ScriptedChatModel(responses=[AIMessage(content='',tool_calls=[{'name':'get_finding_detail','args':{'finding_id':fid},'id':'get'}]),
            AIMessage(content='',tool_calls=[{'name':'update_finding_report','args':{'finding_id':fid,'report_markdown':MARKDOWN,'evidence_version':0},'id':'save'}]),AIMessage(content='Saved.')])
        async with TaskOwner(owned,auxiliary=True):
            job = await registry_jobs.claim(owned)
            with patch('dream.agents.reporter.get_model',return_value=model): await registry_jobs.run_job(owned,job)
        self.assertEqual((await self.store.get_finding(fid))['report_status'],'current')
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval('SELECT state FROM registry_jobs'),'completed')

    async def test_reporter_loads_owasp_skill_and_writes_category_in_report(self):
        from dream import reporter, report
        cfg = await self.reg.get('reporter')
        self.assertIn('skill', cfg['tools'])
        self.assertEqual(cfg['skills'], ['owasp-top10-2025'])
        # Probe-capable skills and MCP stay forbidden for the reporter.
        with self.assertRaisesRegex(ValueError, 'knowledge-only'):
            await self.reg.bindings('reporter', BindingsInput(tools=cfg['tools'], skills=['web-exploit']))
        # An install seeded before this skill existed receives the binding once.
        async with self.pool.acquire() as con:
            await con.execute("DELETE FROM registry_agent_skills WHERE agent_key='reporter'")
            await con.execute("DELETE FROM registry_seed_flags WHERE key='reporter-owasp-skill-v1'")
        await self.reg.seed()
        self.assertEqual((await self.reg.get('reporter'))['skills'], ['owasp-top10-2025'])
        fid = await self.store.report_finding(0, 'sqli login bypass', severity='critical')
        body = '## 1. Overview\n**OWASP Category:** A05:2025 – Injection\n\nSQLi in login.'
        model = ScriptedChatModel(responses=[
            AIMessage(content='', tool_calls=[{'name': 'skill', 'args': {}, 'id': 'list'}]),
            AIMessage(content='', tool_calls=[{'name': 'skill', 'args': {'name': 'owasp-top10-2025'}, 'id': 'skill'}]),
            AIMessage(content='', tool_calls=[{'name': 'skill', 'args': {'name': 'owasp-top10-2025',
                                               'reference': 'references/A05.md'}, 'id': 'ref'}]),
            AIMessage(content='', tool_calls=[{'name': 'update_finding_report', 'id': 'save', 'args': {
                'finding_id': fid, 'report_markdown': body, 'evidence_version': 0}}]),
            AIMessage(content='Saved.')])
        with patch('dream.agents.reporter.get_model', return_value=model):
            await reporter.synthesize_finding_report(self.store, fid)
        self.assertIn('skill', model.bound_tools)
        seen = str(model.seen_messages)
        self.assertIn('Knowledge-only skill', seen)
        self.assertIn('Injection', seen)
        # Nothing besides the report text is stored for the classification.
        self.assertNotIn('owasp', (await self.store.get_finding(fid))['payload'])
        data = await self.store.report_data()
        md = report.render_reports(data)
        self.assertIn('| A05:2025 – Injection | 1 | 0 | 0 | 0 | 1 |', md)
        self.assertEqual(md.count('**OWASP Category:** A05:2025 – Injection'), 1)
        self.assertNotIn('Category summary', report.render_markdown(data))

    async def test_engine_runs_reporter_trigger_without_duplicate_legacy_auto_report(self):
        from dream.engine import engine as engine_module
        await self.reg.trigger('reporter',TriggerInput(event='finding.created',message='Document'))
        goal = await self.store.add_goal('goal')
        iid = await self.store.add_intent('work')
        fid = await self.store.report_finding(iid,'engine trigger finding')
        model = ScriptedChatModel(responses=[AIMessage(content='',tool_calls=[{
            'name':'update_finding_report','args':{'finding_id':fid,'report_markdown':MARKDOWN,'evidence_version':0},'id':'save'}]),AIMessage(content='Saved.')])
        async def planner(*args,**kwargs):
            while (await engine.store.get_finding(fid))['report_status'] != 'current':
                await asyncio.sleep(0.02)
            await engine.store.prove_goal(goal,fid,'proof')
        async def worker(*args,**kwargs):
            engine._on_finding(iid,'engine trigger finding',fid)
            await asyncio.Event().wait()
        cfg = replace(self.cfg,auto_report=True,proxy_enabled=False,deadline_seconds=15,
                      debounce_seconds=0,heartbeat_seconds=10,planner_timeout_seconds=10)
        with patch.object(engine_module,'CONFIG',cfg),patch.object(engine_module.agents,'build_planner_agent',return_value=Mock(ainvoke=AsyncMock(side_effect=planner))),patch.object(
                engine_module.agents,'build_worker_agent',return_value=Mock(ainvoke=AsyncMock(side_effect=worker))),patch('dream.agents.reporter.get_model',return_value=model):
            engine = engine_module.Engine(self.store,'goal',lambda *_:[],workers=1)
            await asyncio.wait_for(engine.run(),15)
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT count(*) FROM agent_sessions WHERE agent='reporter'"),1)
            self.assertEqual(await con.fetchval('SELECT count(*) FROM registry_jobs'),1)
            self.assertEqual(await con.fetchval('SELECT state FROM registry_jobs'),'completed')

    async def test_agent_profile_precedes_conversation_profile_and_disabled_profile_fails(self):
        for key in ('agent-model','chat-model'):
            await self.reg.profile(ProfileInput(key=key,name=key,model='openai:fixture'))
        await self.reg.configure('specialist',AgentConfig(name='Specialist',profile_key='agent-model'))
        c = await create_conversation(self.pool,'specialist','profile precedence',profile_key='chat-model')
        model = ScriptedChatModel(responses=[AIMessage(content='Agent model used.')])
        with patch('dream.agent_runtime.get_profile_model',return_value=model) as selected:
            await run_conversation(self.pool,c['id'],'hello')
        self.assertEqual(selected.call_args.args[0]['key'],'agent-model')
        await self.reg.profile(ProfileInput(key='agent-model',name='Disabled',model='openai:fixture',enabled=False))
        with self.assertRaisesRegex(ValueError,'disabled'):
            await run_conversation(self.pool,c['id'],'should fail')

    async def test_task_and_tool_events_and_interval_are_queued(self):
        for event in ('task.created','task.completed','task.timeout','tool.called','interval'):
            await self.reg.trigger('specialist',TriggerInput(event=event,message=event,interval_seconds=10 if event=='interval' else None))
        new = await Store.create_task(self.pool,'event task')
        sid = await new.start_agent_session('planner')
        await new.append_agent_event(sid,'tool_end','run',None,'graph_overview',{'output':{}})
        await new.set_status('achieved')
        await new.set_status('timeout')
        await registry_jobs.enqueue(self.pool)
        async with self.pool.acquire() as con:
            events = await con.fetch('SELECT DISTINCT e.event FROM registry_jobs j JOIN registry_events e ON e.id=j.event_id')
        self.assertEqual({r['event'] for r in events},{'task.created','task.completed','task.timeout','tool.called','interval'})

    async def test_management_api_auth_crud_replay_and_validation(self):
        from api.main import app
        app.state.pool = self.pool
        app.state.agent_runs = set()
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://fixture')
        self.addAsyncCleanup(client.aclose)
        with patch.dict(os.environ,{'DREAM_API_TOKEN':'fixture-admin-token'}):
            self.assertEqual((await client.get('/api/agents')).status_code,401)
            client.headers['Authorization'] = 'Bearer fixture-admin-token'
            self.assertEqual((await client.get('/api/agents')).status_code,200)
            r = await client.post('/api/agents',json={'key':'api-agent','name':'Created through API'})
            self.assertEqual(r.status_code,201,r.text)
            r = await client.put('/api/agents/api-agent/prompt',json={'body':'API prompt','expected_revision':1})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual((await client.put('/api/agents/api-agent/prompt',json={'body':'stale','expected_revision':1})).status_code,400)
            c = (await client.post('/api/conversations',json={'agent_key':'api-agent','title':'API chat'})).json()
            with patch('dream.conversations.get_model',return_value=ScriptedChatModel(responses=[AIMessage(content='API reply')])):
                r = await client.post(f"/api/conversations/{c['id']}/messages",json={'message':'hello'})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()['message'],'API reply')
            events = (await client.get(f"/api/conversations/{c['id']}/events")).json()
            self.assertTrue(events['events'])
            self.assertTrue(all(e['phase']==f"conversation:{c['id']}" for e in events['events']))
            self.assertEqual((await client.delete('/api/agents/worker')).status_code,400)
            self.assertEqual((await client.put('/api/profiles',json={'key':'invalid','name':'x','model':'openai:test','api_key_env':'sk-plaintext'})).status_code,422)
            self.assertEqual((await client.delete(f"/api/conversations/{c['id']}")).status_code,200)
            self.assertEqual((await client.delete('/api/agents/api-agent')).status_code,200)
        with patch.dict(os.environ,{'DREAM_API_TOKEN':''}):
            self.assertEqual((await client.get('/api/agents')).status_code,503)

    async def test_mcp_assignment_is_effective_and_unassigned_agent_has_no_mcp(self):
        data = MCPInput(key='fixture',name='Fixture',transport='stdio',command=sys.executable,args=['-B',str(FIXTURE)])
        await self.reg.mcp(data)
        await self.reg.bindings('specialist',BindingsInput(mcp=['fixture']))
        c = await create_conversation(self.pool,'specialist','MCP chat')
        model = ScriptedChatModel(responses=[AIMessage(content='',tool_calls=[{'name':'mcp__fixture__echo','args':{'payload':'{"text": "MCP worked"}'},'id':'mcp'}]),AIMessage(content='Done.')])
        with patch('dream.conversations.get_model',return_value=model): await run_conversation(self.pool,c['id'],'Use echo')
        self.assertIn('mcp__fixture__echo',model.bound_tools)
        self.assertIn('MCP worked',str(model.seen_messages))
        await self.reg.bindings('specialist',BindingsInput())
        fresh = ScriptedChatModel(responses=[AIMessage(content='No tools.')])
        with patch('dream.conversations.get_model',return_value=fresh): await run_conversation(self.pool,c['id'],'Continue without tools')
        self.assertFalse([t for t in fresh.bound_tools if t not in BASE_TOOL_NAMES])

    async def test_wrapup_skips_mcp_connection_but_preserves_fact_save(self):
        from dream.execution import RunControl, execution_scope
        await self.reg.mcp(MCPInput(key='offline',name='Offline fixture',transport='http',url='http://127.0.0.1:1/mcp'))
        await self.reg.bindings('worker',BindingsInput(tools=['record_fact'],mcp=['offline']))
        iid = await self.store.add_intent('save partial result')
        model = ScriptedChatModel(responses=[AIMessage(content='',tool_calls=[{
            'name':'record_fact','args':{'summary':'saved during wrapup'},'id':'save'}]),AIMessage(content='Saved.')])
        with patch('dream.agents.worker.get_model',return_value=model), patch('dream.mcp_runtime.attach',side_effect=AssertionError('no new MCP connection')) as attach:
            worker = build_worker_agent(self.store,iid,'worker',[],self.temp.name,BUILTINS['worker'])
            with execution_scope(RunControl(wrapping_up=True)):
                await worker.ainvoke({'messages':[HumanMessage('Save only')]},config={'configurable':{'thread_id':'wrapup'}})
        attach.assert_not_called()
        self.assertEqual((await self.store.list_facts())[0]['payload']['summary'],'saved during wrapup')


class MCPTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_server_process_is_removed_on_session_exit(self):
        with tempfile.TemporaryDirectory() as temp:
            marker = Path(temp)/'server.pid'
            server = MCPInput(key='cleanup',name='Cleanup',transport='stdio',command=sys.executable,
                args=['-B',str(FIXTURE),'--marker',str(marker)]).model_dump()
            async with AsyncExitStack() as stack:
                await attach(stack,[server])
                pid = int(marker.read_text())
            if os.name == 'nt':
                import ctypes
                kernel = ctypes.windll.kernel32
                handle = kernel.OpenProcess(0x00100000,False,pid)
                if handle:
                    try: self.assertEqual(kernel.WaitForSingleObject(handle,0),0)
                    finally: kernel.CloseHandle(handle)
            else:
                with self.assertRaises(ProcessLookupError): os.kill(pid,0)

    async def test_stdio_discovery_env_tool_call_and_cancellation(self):
        server = MCPInput(key='fixture',name='Fixture',transport='stdio',command=sys.executable,args=['-B',str(FIXTURE)],env_refs={'DREAM_MCP_FIXTURE_VALUE':'DREAM_MCP_TEST_ENV'}).model_dump()
        with patch.dict(os.environ,{'DREAM_MCP_TEST_ENV':'explicit-fixture-value'}):
            definitions = await discover(server)
            self.assertEqual({t['name'] for t in definitions},{'echo','environment','slow'})
            async with AsyncExitStack() as stack:
                ts = {t.name:t for t in await attach(stack,[server])}
                result = await ts['mcp__fixture__environment'].ainvoke({'payload': '{}'})
                self.assertIn('explicit-fixture-value',str(result))
                with self.assertRaises(TimeoutError):
                    async with asyncio.timeout(0.1): await ts['mcp__fixture__slow'].ainvoke({'payload': '{"seconds": 30}'})

    async def test_streamable_http_and_sse_use_actual_local_sdk_servers(self):
        for transport in ('streamable-http','sse'):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
            process = await asyncio.create_subprocess_exec(sys.executable,'-B',str(FIXTURE),'--transport',transport,'--port',str(port),
                stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
            try:
                for _ in range(100):
                    try:
                        reader,writer = await asyncio.open_connection('127.0.0.1',port)
                        writer.close(); await writer.wait_closed(); break
                    except OSError: await asyncio.sleep(0.05)
                server = MCPInput(key='local',name='Local',transport='http' if transport=='streamable-http' else 'sse',url=f"http://127.0.0.1:{port}/{'mcp' if transport=='streamable-http' else 'sse'}").model_dump()
                async with AsyncExitStack() as stack:
                    ts = {t.name:t for t in await attach(stack,[server])}
                    result = await ts['mcp__local__echo'].ainvoke({'payload': '{"text": "local transport"}'})
                    self.assertIn('local transport',str(result))
            finally:
                process.terminate()
                await asyncio.wait_for(process.wait(),5)


if __name__ == '__main__':
    unittest.main()
