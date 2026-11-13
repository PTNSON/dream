"""Task Pause/Resume/Stop: real PG locks, entrypoint subprocesses and scripted Engine."""
import asyncio
from dataclasses import replace
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
import httpx
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool

import test_task_manager as fixtures
from test_agent_context import ContextChatModel
from dream.config import CONFIG
from dream.recovery import TaskOwner, TaskBusy, TaskControlConflict
from dream.storage import Store
from dream.storage.db import _SCHEMA
from dream.task_manager import TaskManager
from dream.task_process import run_admitted
from dream import main as cli


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set a dedicated DREAM_TEST_PG_DSN')
class TaskControlTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.TaskManagerTests.asyncSetUp
    task = fixtures.TaskManagerTests.task
    sql = fixtures.TaskManagerTests.sql
    fixture = fixtures.TaskManagerTests.fixture
    wait_for_fact = fixtures.TaskManagerTests.wait_for_fact

    async def wait_state(self, task_id, expected, manager=None):
        manager = manager or self.manager
        async with asyncio.timeout(15):
            while (await self.queue.detail(task_id))['execution_state'] != expected:
                await manager._reconcile()
                await asyncio.sleep(0.02)

    async def test_pause_queued_preserves_graph_mode_workers_and_returns_to_fifo_tail(self):
        first,second = await self.task(start=True,workers=7),await self.task(start=True)
        paused = await self.queue.control(first,'pause','operator pause')
        self.assertEqual(paused['execution_state'],'paused')
        self.assertEqual(paused['control_reason'],'operator pause')
        self.assertEqual(paused['status'],'open')
        repeated = await self.queue.control(first,'pause','ignored repeated reason')
        self.assertEqual(repeated['control_requested_at'],paused['control_requested_at'])
        self.assertEqual(repeated['control_reason'],'operator pause')
        with self.assertRaises(TaskControlConflict): await self.queue.enqueue(first)
        with self.assertRaises(TaskControlConflict):
            async with TaskOwner(Store(self.pool,first),auxiliary=True): pass
        resumed=await self.queue.resume(first)
        self.assertEqual(resumed['queue_position'],2)
        self.assertEqual(resumed['workers'],7)
        self.assertEqual(resumed['mode'],'bootstrap')
        self.assertIsNone(resumed['control_action'])
        self.assertEqual((await self.manager._claim())['exploration_id'],second)
        with self.assertRaises(TaskControlConflict): await self.queue.resume(first)

    async def test_stop_draft_is_terminal_idempotent_and_preserves_fact(self):
        task_id=await self.task()
        await Store(self.pool,task_id).record_fact(0,'observation remains')
        iid=await Store(self.pool,task_id).add_intent('not executed')
        stopped=await self.queue.control(task_id,'stop','user finished lab')
        self.assertEqual(stopped['status'],'stopped')
        self.assertEqual(stopped['execution_state'],'stopped')
        self.assertEqual(await self.sql('SELECT state FROM exploration_nodes WHERE id=$1',iid),'stopped')
        repeated=await self.queue.control(task_id,'stop')
        self.assertEqual(repeated['control_ack_at'],stopped['control_ack_at'])
        with self.assertRaises(ValueError): await self.queue.enqueue(task_id)
        with self.assertRaises(TaskControlConflict): await self.queue.resume(task_id)
        with self.assertRaises(TaskControlConflict): await self.queue.control(task_id,'pause')
        for status in ('achieved','failed','timeout'):
            await Store(self.pool,task_id).set_status(status)
            self.assertEqual(await Store(self.pool,task_id).status(),'stopped')
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact'",task_id),1)

    async def test_pending_pause_does_not_ack_until_owner_releases_and_stop_can_override(self):
        task_id=await self.task(start=True)
        row=await self.manager._claim()
        async with self.pool.acquire() as lock:
            await lock.fetchval('SELECT pg_advisory_lock(hashtextextended($1,0))',f'dream-task-execution:{task_id}')
            pausing=await self.queue.control(task_id,'pause')
            self.assertEqual(pausing['execution_state'],'pausing')
            self.assertIsNone(pausing['control_ack_at'])
            with self.assertRaises(TaskControlConflict): await self.queue.resume(task_id)
            stopping=await self.queue.control(task_id,'stop')
            self.assertEqual(stopping['execution_state'],'stopping')
            self.assertEqual(stopping['status'],'stopped')
            await self.manager._reconcile()
            self.assertEqual((await self.queue.detail(task_id))['execution_state'],'stopping')
            await lock.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))',f'dream-task-execution:{task_id}')
        await self.wait_state(task_id,'stopped')
        called=AsyncMock()
        await run_admitted(self.pool,task_id,row['token'],execute=called)
        called.assert_not_awaited()

    async def test_pause_during_goals_initialization_normalizes_without_replaying_goals(self):
        task_id=await self.task(start=True)
        row=await self.manager._claim()
        # Hold only an initialized runtime, not a live test coroutine owner which
        # would be cancelled by the heartbeat during the Stop assertion.
        async with TaskOwner(Store(self.pool,task_id),initialize=True,admission_token=row['token']): pass
        self.assertEqual((await self.queue.control(task_id,'pause'))['execution_state'],'paused')
        resumed=await self.queue.resume(task_id)
        self.assertEqual(resumed['mode'],'resume')
        self.assertEqual(await self.sql('SELECT phase FROM task_runtime WHERE exploration_id=$1',task_id),'ready')
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal'",task_id),1)

    async def test_claim_and_goal_completion_respect_committed_pause_barrier(self):
        task_id=await self.task()
        store=Store(self.pool,task_id)
        await store.add_goal('goal')
        await store.add_intent('unexecuted')
        async with self.pool.acquire() as con:
            await con.execute("UPDATE exploration_nodes SET state='met' WHERE exploration_id=$1 AND kind='goal'",task_id)
        await self.queue.control(task_id,'pause')
        self.assertIsNone(await store.claim_next('must not run'))
        self.assertFalse(await store.complete_if_goals_met())
        self.assertEqual(await store.status(),'open')

    async def test_terminal_completion_wins_without_being_reopened_by_control(self):
        for _ in range(5):
            task_id=await self.task()
            store=Store(self.pool,task_id)
            await store.add_goal('goal')
            async with self.pool.acquire() as con:
                await con.execute("UPDATE exploration_nodes SET state='met' WHERE exploration_id=$1 AND kind='goal'",task_id)
            result=await asyncio.gather(store.complete_if_goals_met(),self.queue.control(task_id,'stop'),return_exceptions=True)
            status=await store.status()
            self.assertIn(status,('achieved','stopped'))
            self.assertFalse(await store.complete_if_goals_met())
            if status=='achieved': self.assertIsInstance(result[1],TaskControlConflict)
            else: self.assertEqual((await self.queue.detail(task_id))['execution_state'],'stopped')

    async def test_ready_resume_keeps_deadline_and_does_not_recreate_goals(self):
        task_id=await self.task()
        store=Store(self.pool,task_id)
        async with TaskOwner(store,initialize=True) as owner:
            await owner.mark_ready()
            await owner.prepare_budget()
            await store.add_goal('preserved')
        deadline=await self.sql('SELECT deadline_at FROM task_runtime WHERE exploration_id=$1',task_id)
        await self.queue.control(task_id,'pause')
        resumed=await self.queue.resume(task_id)
        self.assertEqual(resumed['mode'],'resume')
        row=await self.manager._claim()
        async with TaskOwner(Store(self.pool,task_id),resume=True,admission_token=row['token']) as owner:
            await owner.prepare_budget()
        self.assertEqual(await self.sql('SELECT deadline_at FROM task_runtime WHERE exploration_id=$1',task_id),deadline)
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal'",task_id),1)

    async def test_pause_resumes_intent_with_fresh_worker_run_budget(self):
        task_id=await self.task()
        store=Store(self.pool,task_id)
        intent_id=await store.add_intent('resume from checkpoint')
        async with TaskOwner(store,initialize=True) as owner:
            await owner.mark_ready()
        await self.queue.enqueue(task_id)
        await self.manager._claim()
        async with self.pool.acquire() as con:
            await con.execute("UPDATE exploration_nodes SET state='running',run_started_at=clock_timestamp()-interval '2 hours', "
                              "run_deadline_at=clock_timestamp()-interval '1 hour' WHERE id=$1",intent_id)
        paused=await self.queue.control(task_id,'pause')
        self.assertEqual(paused['execution_state'],'paused')
        self.assertIsNotNone(await self.sql('SELECT run_deadline_at FROM exploration_nodes WHERE id=$1',intent_id))
        await self.queue.resume(task_id)
        self.assertIsNone(await self.sql('SELECT run_deadline_at FROM exploration_nodes WHERE id=$1',intent_id))
        self.assertIsNone(await self.sql('SELECT run_started_at FROM exploration_nodes WHERE id=$1',intent_id))
        row=await self.manager._claim()
        resumed_store=Store(self.pool,task_id)
        async with TaskOwner(resumed_store,resume=True,admission_token=row['token']):
            with patch('dream.config.CONFIG',replace(CONFIG,run_timeout_seconds=1200)):
                claimed=await resumed_store.claim_next('worker')
        self.assertEqual(claimed['id'],intent_id)
        self.assertGreater(claimed['run_remaining_seconds'],1190)

    async def test_remote_pause_reaches_surviving_process_without_manager_handle(self):
        task_id=await self.task(start=True)
        proc=await self.fixture(await self.manager._claim(),wait=True)
        await self.wait_for_fact(task_id)
        self.manager.children.pop(task_id)  # Replacement API has no old OS process handle.
        self.addAsyncCleanup(self.reap,proc)
        replacement=TaskManager(self.pool,max_tasks=1)
        await replacement._reconcile()
        self.assertEqual((await self.queue.detail(task_id))['execution_state'],'running')
        self.assertEqual((await self.queue.control(task_id,'pause'))['execution_state'],'pausing')
        self.assertEqual(await asyncio.wait_for(proc.wait(),10),0)
        await self.wait_state(task_id,'paused',replacement)
        self.assertEqual((await self.queue.resume(task_id))['mode'],'resume')
        resumed=await self.fixture(await replacement._claim())
        self.assertEqual(await asyncio.wait_for(resumed.wait(),10),0)
        self.assertEqual((await self.queue.detail(task_id))['status'],'achieved')
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal'",task_id),1)

    async def reap(self,proc):
        if proc.returncode is None: proc.kill()
        await proc.wait()

    async def test_remote_stop_terminates_process_and_preserves_committed_observations(self):
        task_id=await self.task(start=True)
        proc=await self.fixture(await self.manager._claim(),wait=True)
        await self.wait_for_fact(task_id)
        self.manager.children.pop(task_id)
        self.addAsyncCleanup(self.reap,proc)
        await self.queue.control(task_id,'stop')
        await asyncio.wait_for(proc.wait(),10)
        await self.wait_state(task_id,'stopped')
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact'",task_id),1)

    async def test_uncooperative_surviving_process_uses_its_own_hard_stop(self):
        task_id=await self.task(start=True)
        with patch.dict(os.environ,{'DREAM_FIXTURE_IGNORE_CANCEL':'1'}):
            proc=await self.fixture(await self.manager._claim(),wait=True)
        await self.wait_for_fact(task_id)
        self.manager.children.pop(task_id)
        self.addAsyncCleanup(self.reap,proc)
        await self.queue.control(task_id,'pause')
        await asyncio.wait_for(proc.wait(),10)
        self.assertNotEqual(proc.returncode,0)
        await self.wait_state(task_id,'paused')

    async def test_direct_cli_owner_observes_control_from_heartbeat(self):
        store=await Store.create_task(self.pool,'direct CLI fixture')
        ready=asyncio.Event()
        async def run():
            async with TaskOwner(store,initialize=True) as owner:
                await owner.mark_ready()
                await store.record_fact(0,'CLI observation')
                ready.set()
                await asyncio.Event().wait()
        running=asyncio.create_task(run())
        try:
            await ready.wait()
            paused=await self.queue.control(store.exp_id,'pause')
            self.assertEqual(paused['execution_state'],'pausing')
            with self.assertRaises(asyncio.CancelledError): await asyncio.wait_for(running,5)
            await self.wait_state(store.exp_id,'paused')
        finally:
            running.cancel();await asyncio.gather(running,return_exceptions=True)

    async def test_api_control_auth_validation_conflict_and_status(self):
        from api.tasks import router
        from api.registry import conflict_handler
        app=FastAPI();app.state.pool=self.pool;app.include_router(router)
        app.add_exception_handler(ValueError,conflict_handler)
        task_id=await self.task(start=True)
        with patch.dict(os.environ,{'DREAM_API_TOKEN':'local-control-test'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                self.assertEqual((await client.post(f'/api/tasks/{task_id}/pause')).status_code,401)
                client.headers['Authorization']='Bearer local-control-test'
                self.assertEqual((await client.post(f'/api/tasks/{task_id}/pause',json={'unknown':True})).status_code,422)
                paused=await client.post(f'/api/tasks/{task_id}/pause',json={'reason':'pause review'})
                self.assertEqual(paused.status_code,202)
                self.assertEqual(paused.json()['execution_state'],'paused')
                conflict=await client.post(f'/api/tasks/{task_id}/start')
                self.assertEqual(conflict.status_code,409)
                self.assertIn('Resume',conflict.json()['detail'])
                self.assertEqual((await client.post(f'/api/tasks/{task_id}/resume')).status_code,202)
                stopped=await client.post(f'/api/tasks/{task_id}/stop')
                self.assertEqual(stopped.status_code,202)
                self.assertEqual(stopped.json()['status'],'stopped')
                self.assertEqual((await client.post(f'/api/tasks/{task_id}/resume')).status_code,409)

    async def test_schema_upgrade_preserves_old_queue_rows_and_is_idempotent(self):
        task_id=await self.task(start=True)
        ticket=(await self.queue.detail(task_id))['ticket']
        async with self.pool.acquire() as con:
            await con.execute('ALTER TABLE explorations DROP CONSTRAINT explorations_status_check')
            await con.execute("ALTER TABLE explorations ADD CONSTRAINT explorations_status_check CHECK(status IN ('open','achieved','failed','timeout','stalled'))")
            await con.execute('ALTER TABLE task_executions DROP CONSTRAINT task_executions_state_check')
            await con.execute("ALTER TABLE task_executions ADD CONSTRAINT task_executions_state_check CHECK(state IN ('draft','queued','running','completed','failed','interrupted','cancelled'))")
            for column in ('control_action','control_reason','control_requested_at','control_ack_at'):
                await con.execute('ALTER TABLE task_executions DROP COLUMN '+column)
            await con.execute(_SCHEMA);await con.execute(_SCHEMA)
        self.assertEqual((await self.queue.detail(task_id))['ticket'],ticket)
        self.assertEqual((await self.queue.control(task_id,'stop'))['status'],'stopped')

    async def test_paused_tasks_do_not_accumulate_interval_events(self):
        from dream.registry import Registry, AgentInput, TriggerInput
        from dream.registry_jobs import enqueue
        registry=Registry(self.pool);await registry.seed()
        await registry.create(AgentInput(key='pause-fixture',name='pause fixture'))
        await registry.trigger('pause-fixture',TriggerInput(event='interval',message='local interval fixture',enabled=True,interval_seconds=10))
        task_id=await self.task(start=True)
        await self.queue.control(task_id,'pause')
        await enqueue(self.pool)
        self.assertEqual(await self.sql("SELECT count(*) FROM registry_events WHERE exploration_id=$1 AND event='interval'",task_id),0)

    async def test_pausing_auxiliary_job_does_not_cancel_the_shared_registry_scheduler(self):
        from dream.registry import Registry,AgentInput,TriggerInput
        from dream import registry_jobs
        registry=Registry(self.pool);await registry.seed()
        await registry.create(AgentInput(key='aux-fixture',name='aux fixture'))
        await registry.trigger('aux-fixture',TriggerInput(event='task.created',message='local task fixture'))
        first=await self.task()
        entered=asyncio.Event()
        async def run_job(store,job):
            if store.exp_id==first:
                entered.set()
                await asyncio.Event().wait()
            async with store.pool.acquire() as con:
                await con.execute("UPDATE registry_jobs SET state='completed' WHERE id=$1",job['id'])
        with patch.object(registry_jobs,'run_job',side_effect=run_job):
            service=asyncio.create_task(registry_jobs.service_once(self.pool))
            try:
                await asyncio.wait_for(entered.wait(),5)
                await self.queue.control(first,'pause')
                await asyncio.wait_for(service,5)
                self.assertFalse(service.cancelled())
                await self.wait_state(first,'paused')
                second=await self.task()
                await registry_jobs.service_once(self.pool)
                self.assertEqual(await self.sql("SELECT j.state FROM registry_jobs j JOIN registry_events e ON e.id=j.event_id WHERE e.exploration_id=$1",second),'completed')
            finally:
                service.cancel();await asyncio.gather(service,return_exceptions=True)

    async def test_actual_engine_pause_preserves_worker_checkpoint_and_frontier(self):
        from dream.engine import engine as engine_module
        from dream import agents
        observed=asyncio.Event()
        task_id=await self.task(start=True)
        row=await self.manager._claim()
        async def decompose(store,*_):
            await store.add_goal('scripted observation')
            await store.add_intent('scripted local tool')
        async def local_observation():
            """Commit a harmless observation, then remain inside a cancellable tool."""
            from dream.recovery import current_owner
            store=current_owner().store
            iid=await self.sql("SELECT id FROM exploration_nodes WHERE exploration_id=$1 AND kind='intent'",task_id)
            await store.record_fact(iid,'saved before user pause')
            observed.set()
            await asyncio.Event().wait()
        domain=lambda *_:[StructuredTool.from_function(coroutine=local_observation,name='local_observation')]
        planner=SimpleNamespace(ainvoke=AsyncMock(return_value={}))
        model=ContextChatModel(responses=[AIMessage(content='',tool_calls=[{'name':'local_observation','args':{},'id':'pause-call'}])])
        cfg=replace(CONFIG,proxy_enabled=False,auto_report=False,deadline_seconds=120,heartbeat_seconds=0.1,debounce_seconds=0,stagnation_rounds=0)
        with patch.object(cli,'_decompose',decompose),patch.object(cli,'_finish_task',new=AsyncMock()), \
                patch.object(cli,'default_domain_tools',domain),patch.object(engine_module,'CONFIG',cfg), \
                patch.object(engine_module.agents,'build_planner_agent',return_value=planner), \
                patch('dream.agents.worker.get_model',return_value=model):
            running=asyncio.create_task(run_admitted(self.pool,task_id,row['token'],execute=cli.execute_task))
            try:
                # Cold LangGraph/checkpointer assembly can exceed 15s on Windows.
                # This is fixture startup, not the task's configured run deadline.
                await asyncio.wait_for(observed.wait(),45 if os.name == 'nt' else 15)
                await self.queue.control(task_id,'pause')
                with self.assertRaises(asyncio.CancelledError): await asyncio.wait_for(running,10)
            finally:
                running.cancel();await asyncio.gather(running,return_exceptions=True)
        await self.wait_state(task_id,'paused')
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact'",task_id),1)
        self.assertEqual(await self.sql("SELECT state FROM exploration_nodes WHERE exploration_id=$1 AND kind='intent'",task_id),'open')
        self.assertTrue(await self.sql("SELECT (payload->>'_resume_pending')::boolean FROM exploration_nodes WHERE exploration_id=$1 AND kind='intent'",task_id))
        self.assertGreater(await self.sql('SELECT count(*) FROM agent_checkpoints WHERE exploration_id=$1',task_id),0)
