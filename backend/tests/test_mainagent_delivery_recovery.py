"""Transient scheduler failure and real owner-process crashes around steering delivery."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg
import httpx
from fastapi import FastAPI
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import Field

import test_task_manager as fixtures
from test_reporter import ScriptedChatModel
from dream.agents._shared import make_pre_model_hook
from dream.agents.worker import build_worker_agent
from dream.engine.engine import Engine
from dream.recovery import TaskOwner
from dream.storage import Store
from dream.task_chat import TaskChat, service
from dream.task_directives import TaskDirectives, deliver, worker_corrections


class RecordingModel(ScriptedChatModel):
    received: list = Field(default_factory=list)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.received.append(messages)
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


class BlockFirstModel(ScriptedChatModel):
    started: object
    calls: int = 0

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls += 1
        if self.calls==1:
            self.started.set()
            await asyncio.Event().wait()
        return await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kwargs)


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set dedicated DREAM_TEST_PG_DSN')
class MainAgentDeliveryRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await fixtures.TaskManagerTests.asyncSetUp(self)
        from dream.registry import Registry
        from dream.agent_runtime import seed_catalog
        await Registry(self.pool).seed()
        await seed_catalog(self.pool)
    task = fixtures.TaskManagerTests.task
    sql = fixtures.TaskManagerTests.sql

    async def stop(self, task):
        task.cancel()
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 8)

    async def wait_until(self, predicate):
        async with asyncio.timeout(12):
            while not await predicate():
                await asyncio.sleep(0.03)

    async def test_poll_failure_recovers_and_health_reports_readiness(self):
        class FailOnce:
            failed = False
            def get_max_size(inner):
                return self.pool.get_max_size()
            def acquire(inner):
                if not inner.failed:
                    inner.failed = True
                    raise asyncpg.ConnectionDoesNotExistError('injected transient poll failure')
                return self.pool.acquire()
        tid = await self.task()
        chat = TaskChat(self.pool)
        cid = int((await chat.create(tid))['id'])
        turn = await chat.send(tid, cid, 'local queued message', 'unique-message')
        status = {}
        from api.main import health
        app = FastAPI()
        app.add_api_route('/api/health', health)
        app.state.chat_service_status = status
        model = ScriptedChatModel(responses=[AIMessage(content='recovered answer')])
        with patch('dream.agents.mainagent.get_model', return_value=model), self.assertLogs('dream.task_chat', level='ERROR'):
            scheduler = asyncio.create_task(service(FailOnce(), status=status))
            app.state.chat_service = scheduler
            try:
                async def retrying():return status.get('state')=='retrying'
                await self.wait_until(retrying)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local') as client:
                    self.assertEqual((await client.get('/api/health')).status_code, 503)
                    async def completed():return not (await chat.status(tid))['running']
                    await self.wait_until(completed)
                    result=(await chat.history(tid,cid))['turns']
                    self.assertEqual(len(result),1)
                    self.assertEqual((result[0]['id'],result[0]['state'],result[0]['reply']), (turn['id'],'completed','recovered answer'))
                    self.assertEqual((await client.get('/api/health')).status_code,200)
            finally:
                await self.stop(scheduler)
        self.assertEqual(status['state'],'stopped')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local') as client:
            self.assertEqual((await client.get('/api/health')).status_code,503)
        self.assertEqual(self.pool.get_idle_size(),self.pool.get_size())

    async def test_runner_failure_is_logged_and_orphan_is_not_replayed(self):
        import uuid
        tid = await self.task()
        chat = TaskChat(self.pool)
        cid = int((await chat.create(tid))['id'])
        original = await chat.send(tid,cid,'uncertain turn')
        real_run = TaskChat.run
        failed = False
        async def fail_once(runner, turn_id):
            nonlocal failed
            if not failed:
                failed = True
                async with self.pool.acquire() as con:
                    await con.execute("UPDATE task_chat_turns SET state='running',token=$2 WHERE id=$1",turn_id,uuid.uuid4())
                raise asyncpg.ConnectionDoesNotExistError('injected runner failure')
            return await real_run(runner,turn_id)
        model = ScriptedChatModel(responses=[AIMessage(content='new turn only')])
        with patch.object(TaskChat,'run',fail_once),patch('dream.agents.mainagent.get_model',return_value=model),self.assertLogs('dream.task_chat',level='ERROR'):
            scheduler=asyncio.create_task(service(self.pool))
            try:
                async def interrupted():return await self.sql('SELECT state FROM task_chat_turns WHERE id=$1',int(original['id']))=='interrupted'
                await self.wait_until(interrupted)
                await chat.send(tid,cid,'new explicit request')
                async def completed():return not (await chat.status(tid))['running']
                await self.wait_until(completed)
                history=(await chat.history(tid,cid))['turns']
                self.assertEqual([r['state'] for r in history],['interrupted','completed'])
                self.assertEqual(history[1]['reply'],'new turn only')
            finally:
                await self.stop(scheduler)

    async def test_poll_failure_interrupts_active_turn_releases_locks_and_accepts_new_turn(self):
        started=asyncio.Event()
        class Connection:
            def __init__(inner, con, pool):inner.con,inner.pool=con,pool
            def __getattr__(inner, name):return getattr(inner.con,name)
            async def fetch(inner, query, *args, **kwargs):
                if query.startswith('SELECT id FROM task_chat_turns WHERE state') and started.is_set() and not inner.pool.failed:
                    inner.pool.failed=True
                    raise asyncpg.ConnectionDoesNotExistError('injected poll failure while model active')
                return await inner.con.fetch(query,*args,**kwargs)
        class FailDuringTurn:
            failed=False
            def get_max_size(inner):return self.pool.get_max_size()
            @asynccontextmanager
            async def acquire(inner, **kwargs):
                async with self.pool.acquire(**kwargs) as con:yield Connection(con,inner)
        tid=await self.task();chat=TaskChat(self.pool)
        cid=int((await chat.create(tid))['id'])
        original=await chat.send(tid,cid,'uncertain active request')
        status={}
        model=BlockFirstModel(started=started,responses=[AIMessage(content='fresh request after recovery')])
        with patch('dream.agents.mainagent.get_model',return_value=model),self.assertLogs('dream.task_chat',level='ERROR'):
            scheduler=asyncio.create_task(service(FailDuringTurn(),status=status))
            try:
                async def recovered():
                    return status.get('state')=='running' and await self.sql('SELECT state FROM task_chat_turns WHERE id=$1',int(original['id']))=='interrupted'
                await self.wait_until(recovered)
                self.assertEqual(model.calls,1) # Never replay the uncertain model call.
                await chat.send(tid,cid,'explicit new request after recovery')
                async def complete():return not (await chat.status(tid))['running']
                await self.wait_until(complete)
                turns=(await chat.history(tid,cid))['turns']
                self.assertEqual([t['state'] for t in turns],['interrupted','completed'])
                self.assertEqual(turns[1]['reply'],'fresh request after recovery')
                self.assertEqual(model.calls,2)
            finally:
                await self.stop(scheduler)
        self.assertEqual(self.pool.get_idle_size(),self.pool.get_size())

    async def test_active_hints_survive_rounds_and_are_task_local(self):
        tid,other = await self.task(),await self.task()
        hint=await TaskDirectives(self.pool,tid).hint('persistent operator direction')
        before=await Store(self.pool,tid).graph_overview()
        await deliver(Engine(Store(self.pool,tid),'local fixture',lambda *_:[]))
        for _ in range(2):
            engine=Engine(Store(self.pool,tid),'local fixture',lambda *_:[])
            overview=await engine.store.context_overview()
            self.assertIn('persistent operator direction',engine._render_round(overview,[],[]))
            self.assertEqual(overview['coverage'],before['coverage'])
        self.assertEqual((await Store(self.pool,other).graph_overview())['operator_hints'],[])
        await self.sql("UPDATE exploration_nodes SET state='consumed' WHERE id=$1 RETURNING id",hint['node_id'])
        self.assertEqual((await Store(self.pool,tid).graph_overview())['operator_hints'],[])

    async def test_delivery_rollback_has_no_ram_effect_and_resume_claim_is_not_rejected(self):
        tid=await self.task()
        store=Store(self.pool,tid)
        engine=Engine(store,'fixture',lambda *_:[])
        cancelled_iid=await store.add_intent('worker must survive a rolled back kill')
        await self.sql("UPDATE exploration_nodes SET state='running' WHERE id=$1 RETURNING id",cancelled_iid)
        sleeper=asyncio.create_task(asyncio.Event().wait())
        self.addAsyncCleanup(self.stop,sleeper)
        engine._work[cancelled_iid]=sleeper
        kill=await TaskDirectives(self.pool,tid).worker(cancelled_iid,'rolled back kill',kill=True)
        hint=await TaskDirectives(self.pool,tid).hint('transactional hint')
        async with self.pool.acquire() as con:
            await con.execute("CREATE FUNCTION fail_directive() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'injected delivery rollback'; END $$")
            await con.execute('CREATE TRIGGER fail_directive BEFORE UPDATE ON task_directives FOR EACH ROW EXECUTE FUNCTION fail_directive()')
        with self.assertRaises(asyncpg.RaiseError):await deliver(engine)
        self.assertEqual(sleeper.cancelling(),0)
        self.assertEqual(engine._triggers,[])
        self.assertFalse(engine._notify.is_set())
        self.assertEqual(await self.sql('SELECT state FROM task_directives WHERE id=$1',hint['directive_id']),'pending')
        async with self.pool.acquire() as con:
            await con.execute('DROP TRIGGER fail_directive ON task_directives')
            await con.execute("UPDATE task_directives SET state='rejected' WHERE id=$1",kill['directive_id'])
        iid=await store.add_intent('recoverable worker')
        await self.sql("UPDATE exploration_nodes SET state='running' WHERE id=$1 RETURNING id",iid)
        steer=await TaskDirectives(self.pool,tid).worker(iid,'correction before resume claim')
        await self.sql("UPDATE exploration_nodes SET state='open',payload=payload || '{\"_resume_pending\":true}'::jsonb WHERE id=$1 RETURNING id",iid)
        await deliver(engine)
        self.assertEqual(await self.sql('SELECT state FROM task_directives WHERE id=$1',steer['directive_id']),'pending')
        await self.sql("UPDATE exploration_nodes SET state='running' WHERE id=$1 RETURNING id",iid)
        updates=await make_pre_model_hook(store=store,intent_id=iid)({'messages':[HumanMessage('local work')]})
        self.assertIn('correction before resume claim',updates['messages'][0].content)
        self.assertEqual(await self.sql('SELECT state FROM task_directives WHERE id=$1',steer['directive_id']),'applied')
        self.assertEqual(await worker_corrections(Store(self.pool,await self.task()),iid,[]),[])

    async def test_applied_kill_survives_engine_recreation_before_worker_hook(self):
        tid=await self.task();store=Store(self.pool,tid)
        iid=await store.add_intent('worker to stop')
        await self.sql("UPDATE exploration_nodes SET state='running' WHERE id=$1 RETURNING id",iid)
        kill=await TaskDirectives(self.pool,tid).worker(iid,'stop this worker',kill=True)
        old=Engine(store,'fixture',lambda *_:[])
        sleeper=asyncio.create_task(asyncio.Event().wait());old._work[iid]=sleeper
        try:
            await deliver(old)
            await asyncio.gather(sleeper,return_exceptions=True)
            self.assertTrue(sleeper.cancelled())
            self.assertEqual(await self.sql('SELECT state FROM task_directives WHERE id=$1',kill['directive_id']),'applied')
            with self.assertRaises(asyncio.CancelledError):
                await make_pre_model_hook(store=Store(self.pool,tid),intent_id=iid)({'messages':[]})
            await self.sql("UPDATE exploration_nodes SET state='done' WHERE id=$1 RETURNING id",iid)
            self.assertEqual(await worker_corrections(store,iid,[]),[])
        finally:
            await self.stop(sleeper)

    async def test_real_process_kill_before_and_after_hook_checkpoint_preserves_steering_once(self):
        for boundary in ('before_hook','after_hook'):
            with self.subTest(boundary=boundary):
                tid=await self.task();iid=await Store(self.pool,tid).add_intent('recover this local worker')
                parts=urlsplit(os.environ['DREAM_TEST_PG_DSN']);query=dict(parse_qsl(parts.query))
                query['options']=f'-csearch_path={self.schema},pg_catalog'
                env=dict(os.environ,DREAM_PG_DSN=urlunsplit(parts._replace(query=urlencode(query))),PYTHONDONTWRITEBYTECODE='1')
                fixture=Path(__file__).parent/'fixtures/directive_recovery_process.py'
                with tempfile.TemporaryDirectory() as temp:
                    ready=Path(temp)/'ready.json'
                    options={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
                    proc=await asyncio.create_subprocess_exec(sys.executable,'-B',str(fixture),str(tid),str(iid),boundary,str(ready),env=env,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE,**options)
                    try:
                        async with asyncio.timeout(15):
                            while not ready.exists():
                                if proc.returncode is not None:self.fail((await proc.stderr.read()).decode(errors='replace'))
                                await asyncio.sleep(0.04)
                        if boundary=='after_hook':
                            self.assertIn('durable worker correction',json.dumps(json.loads(ready.read_text(encoding='utf8'))))
                        proc.kill();await proc.wait()
                        store=Store(self.pool,tid)
                        model=RecordingModel(responses=[AIMessage(content='local worker finished')])
                        with patch('dream.agents.worker.get_model',return_value=model):
                            async with TaskOwner(store,resume=True) as owner:
                                engine=Engine(store,'fixture',lambda *_:[])
                                await deliver(engine) # Claims not installed yet: must retain directives.
                                await engine._recover_intents(owner)
                                intent=await store.claim_next('resumed-worker')
                                self.assertEqual(intent['id'],iid)
                                await engine._execute_intent('resumed-worker',intent)
                                worker=build_worker_agent(store,iid,'readback',[],'.','local fixture')
                                snapshot=await worker.aget_state({'configurable':{'thread_id':f'intent-{iid}'}})
                                corrections=[m for m in snapshot.values['messages'] if (m.id or '').startswith('operator-directive-')]
                                self.assertEqual(len(corrections),1)
                                self.assertIn('durable worker correction',corrections[0].content)
                                self.assertIn('persistent operator focus',engine._render_round(await store.context_overview(),[],[]))
                        self.assertEqual(len(model.received),1)
                        self.assertEqual(sum('durable worker correction' in str(m.content) for m in model.received[0]),1)
                        self.assertEqual((await Store(self.pool,tid).node_detail(iid))['state'],'done')
                    finally:
                        if proc.returncode is None:proc.kill()
                        await proc.wait()
