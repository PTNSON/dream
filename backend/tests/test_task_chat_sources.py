"""MainAgent + source context with actual PG, checkpoints, tools and HTTP contracts."""
import asyncio
import contextvars
from dataclasses import replace
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import httpx
from fastapi import FastAPI
from langchain_core.messages import AIMessage, ToolMessage

import test_task_manager as fixtures
from test_reporter import ScriptedChatModel
from dream.storage import Store
from dream.registry import Registry
from dream.agent_runtime import seed_catalog
from dream.recovery import TaskOwner, TaskBusy, TaskControlConflict
from dream.task_chat import TaskChat, _TurnPool
from dream.task_directives import TaskDirectives, deliver
from dream.engine.engine import Engine


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set dedicated DREAM_TEST_PG_DSN')
class TaskChatSourceTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.TaskManagerTests.asyncSetUp
    task = fixtures.TaskManagerTests.task
    sql = fixtures.TaskManagerTests.sql

    async def ready(self, tid):
        from dream.config import CONFIG
        async with self.pool.acquire() as con:
            await con.execute("INSERT INTO task_runtime(exploration_id,version,phase,workdir) VALUES($1,1,'ready',$2)",tid,os.path.abspath(CONFIG.command_workdir))

    async def registry(self):
        await Registry(self.pool).seed()
        await seed_catalog(self.pool)

    async def test_sources_are_atomic_direct_read_only_and_do_not_change_coverage(self):
        grand = await self.task()
        source = (await self.queue.create('source',source_task_ids=[grand]))['id']
        tid = (await self.queue.create('child',source_task_ids=[source]))['id']
        store, src, indirect = Store(self.pool,tid), Store(self.pool,source), Store(self.pool,grand)
        await src.add_task_scope('url','http://source-context.invalid')
        target = (await src.campaign_target())['id']
        xid = (await src.add_exposure(target,'http://source-context.invalid/a',asset_type='endpoint'))['id']
        si = await src.add_intent('source exposure work',exposure_id=xid)
        sf = await src.record_fact(si,'saved source',detail='full original evidence')
        await src.set_exposure_status(xid,'tested')
        self.assertEqual((await src.graph_overview())['coverage']['tested'],1)
        gf = await indirect.record_fact(0,'indirect private')
        original = (await store.graph_overview())['coverage']
        page = await store.context_nodes('fact',limit=1)
        self.assertEqual(page['nodes'][0]['id'],sf)
        self.assertTrue(page['nodes'][0]['read_only'])
        self.assertEqual((await store.context_node(sf))['payload']['detail'],'full original evidence')
        with self.assertRaises(ValueError):await store.context_node(gf)
        self.assertEqual((await store.context_overview())['coverage'],original)
        self.assertIsNone(await self.sql('SELECT asm_target_id FROM explorations WHERE id=$1',tid))  # no scope gained
        before = await self.sql('SELECT count(*) FROM explorations')
        for ids in ([source,source],[True],[source]*9,[9223372036854775808],[987654321]):
            with self.assertRaises(ValueError):await self.queue.create('invalid',source_task_ids=ids)
        self.assertEqual(await self.sql('SELECT count(*) FROM explorations'),before)
        self.assertFalse(await store.update_finding_report(sf,'overwrite source'))
        await self.sql('DELETE FROM explorations WHERE id=$1 RETURNING id',source)
        with self.assertRaises(ValueError):await store.context_node(sf)

    async def test_source_evidence_snapshots_traces_and_local_derivation(self):
        source = await self.task();tid=(await self.queue.create('consumer',source_task_ids=[source]))['id']
        src,store=Store(self.pool,source),Store(self.pool,tid)
        iid=await src.add_intent('original probe')
        eid=await src.record_evidence('GET','http://saved.invalid/proof',200,{'body':'original request'},{'body':'original response'},node_id=iid)
        fid=await src.report_finding(iid,'saved issue',poc='original PoC',traffic_refs=[{'traffic_id':eid,'role':'proof'}])
        await src.append_activity('worker','result','saved result','full worker output',node_id=iid)
        with self.assertRaises(ValueError):await store.context_worker_output(iid)
        async with self.pool.acquire() as con:await con.execute("UPDATE exploration_nodes SET state='done' WHERE id=$1",iid)
        bindings=await store.context_evidence(fid)
        binding_id=bindings['bindings'][0]['id']
        async with self.pool.acquire() as con:await con.execute('DELETE FROM evidence WHERE id=$1',eid)
        self.assertEqual((await store.context_evidence(fid,binding_id))['bindings'][0]['content']['response']['body'],'original response')
        self.assertEqual((await store.context_worker_output(iid))['final_text'],'full worker output')
        self.assertTrue((await store.context_worker_trace(iid))['inherited'])
        from api.task_chat import router
        app=FastAPI();app.state.pool=self.pool;app.include_router(router)
        step=(await store.context_worker_trace(iid))['steps'][0]['id']
        with patch.dict(os.environ,{'DREAM_API_TOKEN':'local-fixture'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local',headers={'Authorization':'Bearer local-fixture'}) as client:
                result=await client.get(f'/api/tasks/{tid}/context/intents/{iid}/trace?step_ids={step}')
                self.assertEqual(result.status_code,200,result.text)
                self.assertEqual(result.json()['steps'][0]['detail'],'full worker output')
                self.assertEqual((await client.get(f'/api/tasks/{tid}/context/intents/{iid}/output')).json()['final_text'],'full worker output')
        local=await store.add_intent('new work based on evidence',parent_ids=[fid])
        self.assertEqual((await store.node_detail(local))['payload']['source_parents'],[{'node_id':fid,'source_task_id':source}])
        goal=await store.add_goal('reuse proof')
        self.assertTrue(await store.prove_goal(goal,fid,'original evidence satisfies this outcome'))
        self.assertEqual((await store.node_detail(goal))['payload']['proof']['source_task_id'],source)
        with self.assertRaises(ValueError):await store.record_fact(iid,'must remain local')
        with self.assertRaises(ValueError):await store.bind_finding_evidence(fid)
        self.assertEqual((await src.node_detail(fid))['payload']['poc'],'original PoC')

    async def test_context_paging_and_source_tool_permissions(self):
        source=await self.task();tid=(await self.queue.create('consumer',source_task_ids=[source]))['id']
        src,store=Store(self.pool,source),Store(self.pool,tid)
        ids=[await src.record_fact(0,'page marker') for _ in range(4)]
        ids.insert(2,await store.record_fact(0,'page marker'))
        seen=[];cursor=0
        while True:
            page=await store.context_nodes('fact',limit=2,after_id=cursor,query='page marker')
            seen.extend(n['id'] for n in page['nodes'])
            if not page['has_more']:break
            cursor=page['next_after_id']
        self.assertEqual(seen,sorted(ids))
        from dream.tools.mainagent import make_mainagent_tools
        from dream.tools.graph import make_worker_graph_tools
        for tools in (make_mainagent_tools(store),make_worker_graph_tools(store,0,'fixture')):
            by_name={t.name:t for t in tools}
            self.assertIn('list_source_results',by_name)
            self.assertEqual(len((await by_name['list_source_results'].ainvoke({'query':'page marker'}))['nodes']),5)
        self.assertNotIn('Bash',{t.name for t in make_mainagent_tools(store)})

    async def test_mainagent_persists_tools_and_resumes_only_its_conversation(self):
        await self.registry();tid=await self.task();chat=TaskChat(self.pool)
        conv=await chat.create(tid);cid=int(conv['id'])
        first=await chat.send(tid,cid,'remember first direction','click-1')
        self.assertEqual((await chat.send(tid,cid,'remember first direction','click-1'))['id'],first['id'])
        with self.assertRaises(TaskBusy):await chat.send(tid,cid,'overlap')
        model=ScriptedChatModel(responses=[AIMessage(content='',tool_calls=[{'name':'add_hint','args':{'message':'focus on recorded facts'},'id':'hint'}]),AIMessage(content='Hint queued.')])
        with patch('dream.agents.mainagent.get_model',return_value=model):await chat.run(int(first['id']))
        history=await chat.history(tid,cid)
        self.assertEqual(history['turns'][0]['state'],'completed')
        self.assertEqual(history['turns'][0]['reply'],'Hint queued.')
        self.assertIsNotNone(history['turns'][0]['session_id'])
        self.assertEqual(await self.sql('SELECT count(*) FROM task_directives WHERE exploration_id=$1',tid),1)
        second=await chat.send(tid,cid,'follow up direction')
        model=ScriptedChatModel(responses=[AIMessage(content='Remembered.')])
        with patch('dream.agents.mainagent.get_model',return_value=model):await TaskChat(self.pool).run(int(second['id']))
        self.assertTrue(any('remember first direction' in str(m.content) for m in model.seen_messages))
        self.assertTrue(any(isinstance(m,ToolMessage) for m in model.seen_messages))
        fresh=int((await chat.create(tid))['id']);turn=await chat.send(tid,fresh,'new session')
        model=ScriptedChatModel(responses=[AIMessage(content='Fresh.')])
        with patch('dream.agents.mainagent.get_model',return_value=model):await chat.run(int(turn['id']))
        self.assertFalse(any('remember first direction' in str(m.content) for m in model.seen_messages))

    async def test_mainagent_runs_while_engine_owner_is_live_and_cancels_independently(self):
        await self.registry();tid=await self.task();chat=TaskChat(self.pool)
        cid=int((await chat.create(tid))['id']);turn=await chat.send(tid,cid,'show progress')
        entered=asyncio.Event()
        async def hang(*args,**kwargs):entered.set();await asyncio.Event().wait()
        store=Store(self.pool,tid)
        async with TaskOwner(store,initialize=True) as owner:
            await owner.mark_ready()
            from dream.agent_runtime import RuntimeAgent
            with patch('dream.agents.mainagent.get_model',return_value=ScriptedChatModel(responses=[])),patch.object(RuntimeAgent,'ainvoke',side_effect=hang):
                run=asyncio.create_task(chat.run(int(turn['id'])),context=contextvars.Context())
                try:
                    await asyncio.wait_for(entered.wait(),5)
                    self.assertTrue(owner.live())
                    status=await chat.status(tid)
                    self.assertTrue(status['running'])
                    self.assertIsNotNone(status['turn']['session_id'])
                    await chat.cancel(tid)
                    await asyncio.wait_for(run,5)
                    self.assertTrue(owner.live())
                    self.assertEqual(await store.status(),'open')
                finally:
                    run.cancel();await asyncio.gather(run,return_exceptions=True)
        self.assertFalse((await chat.status(tid))['running'])
        self.assertEqual((await chat.history(tid,cid))['turns'][0]['state'],'interrupted')

    async def test_orphan_recovery_retains_input_and_fences_old_writes(self):
        await self.registry();tid=await self.task();chat=TaskChat(self.pool)
        cid=int((await chat.create(tid))['id']);turn=await chat.send(tid,cid,'uncertain old message')
        import uuid
        token=uuid.uuid4()
        async with self.pool.acquire() as con:
            await con.execute("UPDATE task_chat_turns SET state='running',token=$2 WHERE id=$1",int(turn['id']),token)
            stale=Store(_TurnPool(self.pool,con,int(turn['id']),token),tid)
            self.assertTrue(await chat.run(int(turn['id'])))
            with self.assertRaises(asyncio.CancelledError):await stale.record_fact(0,'late stale write')
        history=await chat.history(tid,cid)
        self.assertEqual(history['turns'][0]['state'],'interrupted')
        self.assertEqual(history['turns'][0]['message'],'uncertain old message')
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact'",tid),0)

    async def test_directives_reach_engine_and_reject_foreign_workers(self):
        tid=await self.task();await self.ready(tid);store=Store(self.pool,tid)
        iid=await store.add_intent('running')
        async with self.pool.acquire() as con:await con.execute("UPDATE exploration_nodes SET state='running' WHERE id=$1",iid)
        engine=Engine(store,'fixture',lambda *_:[])
        worker=asyncio.create_task(asyncio.Event().wait());engine._work[iid]=worker
        try:
            directives=TaskDirectives(self.pool,tid)
            hint=await directives.hint('focus here')
            steer=await directives.worker(iid,'use this correction')
            await deliver(engine)
            from dream.agents._shared import make_pre_model_hook
            correction=await make_pre_model_hook(store=store,intent_id=iid)({'messages':[]})
            self.assertIn('use this correction',correction['messages'][0].content)
            self.assertIsNone(engine._drain_steer(iid))
            self.assertTrue(engine._notify.is_set())
            self.assertIn('focus here',engine._render_round({},engine._triggers,[]))
            self.assertEqual(await self.sql('SELECT state FROM task_directives WHERE id=$1',steer['directive_id']),'applied')
            foreign=await self.task();other=await Store(self.pool,foreign).add_intent('foreign')
            with self.assertRaises(ValueError):await directives.worker(other,'cannot reach other task')
            await directives.constraints([{'type':'deny','text':'no brute force'}]);await deliver(engine)
            self.assertIn('no brute force',engine._constraints)
            await directives.worker(iid,'stop unsuitable approach',kill=True);await deliver(engine)
            await asyncio.gather(worker,return_exceptions=True)
            self.assertTrue(worker.cancelled())
        finally:
            worker.cancel();await asyncio.gather(worker,return_exceptions=True)

    async def test_followup_reopens_completed_task_without_resetting_deadline(self):
        tid=await self.task();await self.ready(tid);store=Store(self.pool,tid)
        goal=await store.add_goal('already met');fact=await store.record_fact(0,'saved proof')
        await store.prove_goal(goal,fact,'proof');self.assertTrue(await store.complete_if_goals_met())
        async with self.pool.acquire() as con:
            await con.execute("UPDATE task_runtime SET deadline_at=now()+interval '1 hour' WHERE exploration_id=$1",tid)
        before=await self.sql('SELECT deadline_at FROM task_runtime WHERE exploration_id=$1',tid)
        result=await TaskDirectives(self.pool,tid).intent('one extra verification')
        self.assertEqual((await self.queue.detail(tid))['execution_state'],'queued')
        self.assertFalse(await store.complete_if_goals_met())
        await store.cas_intent_state(result['node_id'],'open','done')
        self.assertTrue(await store.complete_if_goals_met())
        self.assertEqual(await self.sql('SELECT deadline_at FROM task_runtime WHERE exploration_id=$1',tid),before)
        async with self.pool.acquire() as con:await con.execute("UPDATE task_runtime SET deadline_at=now()-interval '1 second' WHERE exploration_id=$1",tid)
        with self.assertRaises(TaskControlConflict):await TaskDirectives(self.pool,tid).goals([{'text':'expired new goal'}])

    async def test_http_auth_creation_read_and_isolation(self):
        from api.task_chat import router
        from api.tasks import router as task_router
        from api.registry import conflict_handler
        from api.graphs import not_found_handler
        from dream.graph_reader import GraphNotFound
        app=FastAPI();app.state.pool=self.pool;app.include_router(router);app.include_router(task_router)
        app.add_exception_handler(ValueError,conflict_handler);app.add_exception_handler(TaskBusy,conflict_handler);app.add_exception_handler(GraphNotFound,not_found_handler)
        with patch.dict(os.environ,{'DREAM_API_TOKEN':'local-fixture'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local') as client:
                tid=await self.task();other=await self.task()
                self.assertEqual((await client.get(f'/api/tasks/{tid}/chat/status')).status_code,401)
                client.headers['Authorization']='Bearer local-fixture'
                child=await client.post('/api/tasks',json={'goal':'consumer','source_task_ids':[str(tid)]})
                self.assertEqual(child.status_code,201,child.text)
                self.assertEqual(child.json()['source_task_ids'],[str(tid)])
                created=await client.post(f'/api/tasks/{tid}/chat/conversations',json={})
                self.assertEqual(created.status_code,201,created.text);cid=created.json()['id']
                sent=await client.post(f'/api/tasks/{tid}/chat/messages',json={'conversation_id':cid,'message':'progress'})
                self.assertEqual(sent.status_code,202,sent.text)
                self.assertEqual((await client.post(f'/api/tasks/{tid}/chat/messages',json={'conversation_id':int(cid),'message':'overlap'})).status_code,409)
                self.assertEqual((await client.get(f'/api/tasks/{other}/chat/conversations/{cid}/messages')).status_code,404)
                self.assertEqual((await client.post(f'/api/tasks/{tid}/chat/stop')).status_code,200)
                fact=await Store(self.pool,tid).record_fact(0,'saved source marker')
                base=f"/api/tasks/{child.json()['id']}/context"
                read=await client.get(base+f'/nodes/{fact}')
                self.assertEqual(read.status_code,200,read.text);self.assertTrue(read.json()['inherited'])
                self.assertEqual(read.headers['cache-control'],'no-store')
                self.assertEqual((await client.get(f'/api/tasks/{other}/context/nodes/{fact}')).status_code,404)

    async def test_mainagent_steers_the_actual_owner_process(self):
        import json
        await self.registry();tid=await self.task()
        parts=urlsplit(os.environ['DREAM_TEST_PG_DSN']);query=dict(parse_qsl(parts.query))
        query['options']=f'-csearch_path={self.schema},pg_catalog'
        env=dict(os.environ,DREAM_PG_DSN=urlunsplit(parts._replace(query=urlencode(query))),PYTHONDONTWRITEBYTECODE='1')
        fixture=Path(__file__).parent/'fixtures/mainagent_process.py'
        with tempfile.TemporaryDirectory() as temp:
            ready=Path(temp)/'ready.json'
            options={'creationflags':__import__('subprocess').CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
            proc=await asyncio.create_subprocess_exec(sys.executable,'-B',str(fixture),str(tid),str(ready),env=env,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL,**options)
            try:
                async with asyncio.timeout(12):
                    while not ready.exists():
                        if proc.returncode is not None:self.fail('owner process exited before readiness')
                        await asyncio.sleep(0.05)
                info=json.loads(ready.read_text(encoding='utf8'))
                self.assertNotEqual(info['pid'],os.getpid())
                chat=TaskChat(self.pool);cid=int((await chat.create(tid))['id'])
                turn=await chat.send(tid,cid,'steer the running worker')
                model=ScriptedChatModel(responses=[AIMessage(content='',tool_calls=[{'name':'steer_work','args':{'intent_id':info['intent_id'],'message':'record this exact correction'},'id':'steer'}]),AIMessage(content='Correction queued.')])
                with patch('dream.agents.mainagent.get_model',return_value=model):await chat.run(int(turn['id']))
                await asyncio.wait_for(proc.wait(),12)
                self.assertEqual(proc.returncode,0)
                facts=await Store(self.pool,tid).list_facts()
                self.assertIn('record this exact correction',facts[0]['payload']['detail'])
                self.assertEqual((await chat.history(tid,cid))['turns'][0]['state'],'completed')
            finally:
                if proc.returncode is None:proc.kill()
                await proc.wait()

    async def test_service_consumes_accepted_turn_and_releases_scheduler_resources(self):
        from dream.task_chat import service
        from api.task_chat import router
        await self.registry();tid=await self.task()
        cid=int((await TaskChat(self.pool).create(tid))['id'])
        app=FastAPI();app.state.pool=self.pool;app.include_router(router)
        model=ScriptedChatModel(responses=[AIMessage(content='Background answer retained.')])
        with patch.dict(os.environ,{'DREAM_API_TOKEN':'local-fixture'}),patch('dream.agents.mainagent.get_model',return_value=model):
            scheduler=asyncio.create_task(service(self.pool))
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local',headers={'Authorization':'Bearer local-fixture'}) as client:
                    response=await client.post(f'/api/tasks/{tid}/chat/messages',json={'conversation_id':str(cid),'message':'progress after client disconnects'})
                    self.assertEqual(response.status_code,202,response.text)
                async with asyncio.timeout(8):
                    while (await TaskChat(self.pool).status(tid))['running']:
                        await asyncio.sleep(0.05)
                turn=(await TaskChat(self.pool).history(tid,cid))['turns'][0]
                self.assertEqual(turn['state'],'completed',turn)
                self.assertEqual(turn['reply'],'Background answer retained.')
            finally:
                scheduler.cancel();await asyncio.gather(scheduler,return_exceptions=True)

    async def test_followup_racing_with_engine_exit_remains_admissible(self):
        tid=await self.task();await self.ready(tid)
        async with self.pool.acquire() as con:
            await con.execute("UPDATE task_executions SET state='running',mode='resume' WHERE exploration_id=$1",tid)
            await con.execute("UPDATE explorations SET status='achieved' WHERE id=$1",tid)
        result=await TaskDirectives(self.pool,tid).intent('explicit work while old Engine exits')
        self.assertEqual((await self.queue.detail(tid))['admission_state'],'running')
        await self.manager._reconcile()
        state=await self.queue.detail(tid)
        self.assertEqual((state['admission_state'],state['mode']),('queued','resume'))
        self.assertEqual(await self.sql('SELECT state FROM task_directives WHERE id=$1',result['directive_id']),'pending')

    async def test_registry_upgrade_adds_mainagent_without_overwriting_worker_settings(self):
        await self.registry()
        from dream.registry import PromptInput
        await Registry(self.pool).save_prompt('worker',PromptInput(body='operator worker customization',expected_revision=1))
        async with self.pool.acquire() as con:
            await con.execute("DELETE FROM registry_agents WHERE key='mainagent'")
        await Registry(self.pool).seed()
        self.assertEqual((await Registry(self.pool).get('mainagent'))['role'],'mainagent')
        self.assertEqual((await Registry(self.pool).get('worker'))['prompt'],'operator worker customization')
        async with self.pool.acquire() as con:
            await con.execute("DELETE FROM registry_tools WHERE name IN ('list_source_results','get_source_evidence')")
        await seed_catalog(self.pool)
        self.assertTrue({'list_source_results','get_source_evidence'}.issubset((await Registry(self.pool).get('worker'))['tools']))
        async with self.pool.acquire() as con:
            await con.execute("DELETE FROM registry_agent_tools WHERE agent_key='worker' AND tool_name='list_source_results'")
        await seed_catalog(self.pool)
        self.assertNotIn('list_source_results',(await Registry(self.pool).get('worker'))['tools'])

