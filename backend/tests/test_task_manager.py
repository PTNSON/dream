"""Task admission, owner races and actual process recovery on isolated PostgreSQL."""
import asyncio
from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import uuid

import asyncpg
from fastapi import FastAPI
import httpx

from dream.config import CONFIG
from dream.recovery import TaskOwner, TaskBusy, RecoveryRequired
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.task_manager import TaskQueue, TaskManager, job_key, MANAGER_KEY
from dream.task_process import run_admitted


class ManagerValidationTests(unittest.TestCase):
    def test_invalid_limits(self):
        for limit in (0, 33, True, '3'):
            with self.assertRaises(ValueError): TaskManager(None, max_tasks=limit)
        with self.assertRaises(ValueError): replace(CONFIG, max_tasks=0)


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set a dedicated DREAM_TEST_PG_DSN')
class TaskManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_control_monitor_failure_records_its_cause_before_interrupting(self):
        from dream import task_process
        task_id = await self.task(start=True)
        row = await self.manager._claim()
        async def execute(*args, **kwargs):
            await asyncio.Event().wait()
        with patch.object(task_process, '_watch_control', AsyncMock(side_effect=TimeoutError('fixture query timeout'))), \
                self.assertLogs('dream.task_process', level='ERROR') as logs:
            with self.assertRaises(asyncio.CancelledError):
                await run_admitted(self.pool, task_id, row['token'], execute=execute)
        detail = await self.queue.detail(task_id)
        self.assertEqual(detail['execution_state'], 'interrupted')
        self.assertIn('control monitor failed (TimeoutError)', detail['error'])
        self.assertTrue(any('fixture query timeout' in line for line in logs.output))

    async def test_control_monitor_does_not_borrow_from_saturated_worker_pool(self):
        from dream import task_process
        task_id = await self.task(start=True)
        row = await self.manager._claim()
        started, finish = asyncio.Event(), asyncio.Event()
        async def execute(*args, **kwargs):
            started.set()
            await finish.wait()
        held = []
        with patch.object(task_process, '_CONTROL_QUERY_TIMEOUT', 0.04):
            task = asyncio.create_task(run_admitted(self.pool, task_id, row['token'], execute=execute))
            try:
                await asyncio.wait_for(started.wait(), 2)
                # Admission owns one slot; occupy all remaining tool/checkpoint slots.
                for _ in range(self.pool.get_max_size() - 1):
                    held.append(await asyncio.wait_for(self.pool.acquire(), 2))
                await asyncio.sleep(0.25)
                self.assertFalse(task.done(), 'Pool pressure must not interrupt managed execution')
                self.assertFalse(task.cancelling())
            finally:
                for con in held:
                    await self.pool.release(con)
                finish.set()
                await asyncio.wait_for(task, 3)

    async def asyncSetUp(self):
        self.schema = 'dream_task_manager_test_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'], init=_init_connection, min_size=2, max_size=10,
            server_settings={'search_path':f'"{self.schema}",pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
            await con.execute(_SCHEMA)
        self.queue = TaskQueue(self.pool)
        self.manager = TaskManager(self.pool, max_tasks=1, shutdown_seconds=2)
        self.addAsyncCleanup(self.manager.close_children)

    async def task(self, **kwargs):
        return (await self.queue.create('local fixture', **kwargs))['id']

    async def sql(self, query, *args):
        async with self.pool.acquire() as con:
            return await con.fetchval(query, *args)

    async def test_draft_creation_is_atomic_and_validated(self):
        task = await self.queue.create('hello', workers=7)
        self.assertEqual(task['execution_state'], 'draft')
        self.assertEqual(task['workers'], 7)
        self.assertIsNone(task['queue_position'])
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='begin'", task['id']),1)
        self.assertEqual((await self.queue.enqueue(task['id']))['workers'],7)
        for args in ({'goal':' '},{'goal':'bad\x00'},{'goal':'x','workers':True}):
            with self.assertRaises(ValueError): await self.queue.create(**args)
        before = await self.sql('SELECT count(*) FROM explorations')
        with patch.object(self.queue,'_enqueue',new=AsyncMock(side_effect=RuntimeError('rollback'))):
            with self.assertRaises(RuntimeError): await self.queue.create('rollback',start=True)
        self.assertEqual(await self.sql('SELECT count(*) FROM explorations'),before)

    async def test_repeated_concurrent_start_preserves_fifo_mode_and_workers(self):
        first, second = await self.task(), await self.task()
        starts = await asyncio.gather(*(self.queue.enqueue(first,workers=2) for _ in range(5)))
        await self.queue.enqueue(second)
        repeated = await self.queue.enqueue(first,workers=9)
        self.assertEqual(repeated['ticket'],starts[0]['ticket'])
        self.assertEqual(repeated['queued_at'],starts[0]['queued_at'])
        self.assertEqual(repeated['mode'],'bootstrap')
        self.assertEqual(repeated['workers'],2)
        self.assertEqual(repeated['queue_position'],1)
        self.assertEqual((await self.manager._claim())['exploration_id'],first)
        self.assertIsNone(await self.manager._claim())
        self.assertEqual((await self.queue.enqueue(first))['execution_state'],'running')

    async def test_remove_queue_requeues_at_tail_never_cancels_running(self):
        first,second = await self.task(start=True),await self.task(start=True)
        await self.queue.cancel_queued(first)
        await self.queue.enqueue(first)
        self.assertEqual((await self.queue.detail(first))['queue_position'],2)
        await self.manager._claim()
        with self.assertRaises(ValueError): await self.queue.cancel_queued(second)

    async def test_cli_cannot_bypass_queue_and_task_owner_still_exclusive(self):
        task_id = await self.task(start=True)
        with self.assertRaises(TaskBusy):
            async with TaskOwner(Store(self.pool,task_id),initialize=True): pass
        claimed = await self.manager._claim()
        with self.assertRaises(TaskBusy):
            async with TaskOwner(Store(self.pool,task_id),initialize=True,admission_token=uuid.uuid4()): pass
        async with TaskOwner(Store(self.pool,task_id),initialize=True,admission_token=claimed['token']):
            with self.assertRaises(TaskBusy):
                async with TaskOwner(Store(self.pool,task_id),auxiliary=True): pass

    async def test_dead_process_is_interrupted_never_automatically_replayed(self):
        task_id = await self.task(start=True)
        row = await self.manager._claim()
        await self.manager._reconcile()
        self.assertEqual((await self.queue.detail(task_id))['execution_state'],'interrupted')
        self.assertIsNone(await self.manager._claim())
        called = AsyncMock()
        await run_admitted(self.pool,task_id,row['token'],execute=called)
        called.assert_not_awaited()
        self.assertEqual((await self.queue.enqueue(task_id))['mode'],'bootstrap')

    async def test_live_orphan_job_occupies_slot_across_new_manager(self):
        first,second = await self.task(start=True),await self.task(start=True)
        await self.manager._claim()
        async with self.pool.acquire() as lock:
            await lock.fetchval('SELECT pg_advisory_lock(hashtextextended($1,0))',job_key(first))
            other = TaskManager(self.pool,max_tasks=1)
            await other._reconcile()
            self.assertEqual((await self.queue.detail(first))['execution_state'],'running')
            self.assertIsNone(await other._claim())
            await lock.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))',job_key(first))
        await other._reconcile()
        self.assertEqual((await other._claim())['exploration_id'],second)

    async def test_auxiliary_owner_is_skipped_and_does_not_poison_bootstrap(self):
        first,second = await self.task(start=True),await self.task(start=True)
        async with TaskOwner(Store(self.pool,first),auxiliary=True):
            self.assertEqual((await self.manager._claim())['exploration_id'],second)
        await self.manager._reconcile()
        row = await self.manager._claim()
        self.assertEqual(row['exploration_id'],first)
        store=Store(self.pool,first)
        async with TaskOwner(store,initialize=True,admission_token=row['token']) as owner:
            await owner.mark_ready()
        self.assertEqual(await self.sql('SELECT version FROM task_runtime WHERE exploration_id=$1',first),1)

    async def test_resume_uses_ready_runtime_and_preserves_deadline(self):
        task_id = await self.task()
        store = Store(self.pool,task_id)
        async with TaskOwner(store,initialize=True) as owner:
            await owner.mark_ready()
            await owner.prepare_budget()
        deadline = await self.sql('SELECT deadline_at FROM task_runtime WHERE exploration_id=$1',task_id)
        await self.queue.enqueue(task_id)
        row = await self.manager._claim()
        self.assertEqual(row['mode'],'resume')
        async with TaskOwner(Store(self.pool,task_id),resume=True,admission_token=row['token']) as owner:
            await owner.prepare_budget()
        self.assertEqual(await self.sql('SELECT deadline_at FROM task_runtime WHERE exploration_id=$1',task_id),deadline)

    async def test_concurrent_admission_never_exceeds_global_limit(self):
        ids=[await self.task(start=True) for _ in range(4)]
        a,b=TaskManager(self.pool,max_tasks=2),TaskManager(self.pool,max_tasks=2)
        rows=await asyncio.gather(a._claim(),b._claim(),a._claim(),b._claim())
        self.assertEqual({row['exploration_id'] for row in rows if row},set(ids[:2]))
        self.assertEqual(await self.sql("SELECT count(*) FROM task_executions WHERE state='running'"),2)

    async def test_job_lock_connection_loss_cancels_its_execution(self):
        task_id=await self.task(start=True)
        row=await self.manager._claim()
        entered=asyncio.Event()
        async def execute(store,*args,**kwargs):
            entered.set()
            await asyncio.Event().wait()
        running=asyncio.create_task(run_admitted(self.pool,task_id,row['token'],execute=execute))
        await entered.wait()
        # Identify the dedicated lock backend for this fixture task. Terminate
        # only this test's connection, never an application database connection.
        async with self.pool.acquire() as con:
            key=await con.fetchval('SELECT hashtextextended($1,0)',job_key(task_id))
            pid=await con.fetchval('SELECT pid FROM pg_locks WHERE locktype=\'advisory\' AND classid=$1::bigint::oid AND objid=$2::bigint::oid AND granted',
                                   (key >> 32) & 0xffffffff,key & 0xffffffff)
            self.assertIsNotNone(pid)
            await con.fetchval('SELECT pg_terminate_backend($1)',pid)
        with self.assertRaises(asyncio.CancelledError): await asyncio.wait_for(running,5)
        self.assertEqual((await self.queue.detail(task_id))['execution_state'],'interrupted')

    async def test_spawn_uses_argument_vector_and_per_task_proxy_configuration(self):
        task_id=await self.task(start=True)
        row=await self.manager._claim()
        proc=AsyncMock();proc.pid=123;proc.returncode=0
        with patch('dream.task_manager.asyncio.create_subprocess_exec',new=AsyncMock(return_value=proc)) as spawn:
            await self.manager._spawn(row)
        args,options=spawn.call_args
        self.assertEqual(args[:4],(sys.executable,'-B','-m','dream.task_process'))
        self.assertEqual(args[4:],(str(task_id),str(row['token'])))
        self.assertNotIn('shell',options)
        self.assertEqual(options['env']['DREAM_PROXY_PORT'],'0')
        self.assertEqual(Path(options['env']['DREAM_PROXY_CONFDIR']).name,f'exp{task_id}')
        self.assertEqual(options['stdin'],asyncio.subprocess.DEVNULL)

    async def test_unfinished_goals_and_terminal_tasks_are_rejected(self):
        unowned=await self.task()
        await Store(self.pool,unowned).add_goal('legacy without runtime')
        with self.assertRaises(RecoveryRequired): await self.queue.enqueue(unowned)
        legacy=await self.task()
        async with TaskOwner(Store(self.pool,legacy),auxiliary=True): pass
        await Store(self.pool,legacy).add_goal('preexisting legacy goal')
        with self.assertRaises(RecoveryRequired): await self.queue.enqueue(legacy)
        with self.assertRaises(RecoveryRequired):
            async with TaskOwner(Store(self.pool,legacy),initialize=True): pass
        task_id = await self.task()
        async with TaskOwner(Store(self.pool,task_id),initialize=True): pass
        self.assertEqual((await self.queue.enqueue(task_id))['mode'],'resume')
        async with self.pool.acquire() as con:
            await con.execute("UPDATE explorations SET status='achieved' WHERE id=$1",task_id)
        with self.assertRaises(RecoveryRequired): await self.queue.enqueue(task_id)
        with self.assertRaises(ValueError): await self.queue.enqueue(True)

    async def test_child_failure_and_cancellation_keep_committed_graph(self):
        for cancel in (False, True):
            task_id = await self.task(start=True)
            row = await self.manager._claim()
            async def execute(store,*args,**kwargs):
                await store.record_fact(0,'committed before interruption')
                if cancel: raise asyncio.CancelledError()
                raise RuntimeError('not a provider request')
            if cancel:
                with self.assertRaises(asyncio.CancelledError): await run_admitted(self.pool,task_id,row['token'],execute=execute)
            else:
                with self.assertLogs('dream.task_process',level='ERROR'):
                    await run_admitted(self.pool,task_id,row['token'],execute=execute)
            self.assertEqual((await self.queue.detail(task_id))['execution_state'],'interrupted' if cancel else 'failed')
            self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact'",task_id),1)

    async def test_api_auth_validation_create_start_and_execution(self):
        from api.tasks import router
        from api.registry import conflict_handler
        app=FastAPI();app.state.pool=self.pool;app.include_router(router)
        app.add_exception_handler(ValueError,conflict_handler)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client, \
                self.env(DREAM_API_TOKEN='local-only-test-token'):
            self.assertEqual((await client.post('/api/tasks',json={'goal':'x'})).status_code,401)
            client.headers['Authorization']='Bearer local-only-test-token'
            self.assertEqual((await client.post('/api/tasks',json={'goal':'x','workers':True})).status_code,422)
            response=await client.post('/api/tasks',json={'goal':'x','workers':4})
            self.assertEqual(response.status_code,201)
            task_id=response.json()['id']
            start=await client.post(f'/api/tasks/{task_id}/start')
            self.assertEqual(start.status_code,202)
            self.assertEqual(start.json()['workers'],4)
            self.assertEqual((await client.get(f'/api/tasks/{task_id}/execution')).json()['execution_state'],'queued')
            self.assertEqual((await client.delete(f'/api/tasks/{task_id}/queue')).json()['execution_state'],'cancelled')

    class env:
        def __init__(self,**values): self.patch=patch.dict(os.environ,values)
        async def __aenter__(self): self.patch.start()
        async def __aexit__(self,*args): self.patch.stop()

    async def fixture(self, row, *, wait=False):
        parts=urlsplit(os.environ['DREAM_TEST_PG_DSN']);query=dict(parse_qsl(parts.query))
        query['options']=f'-csearch_path={self.schema},pg_catalog'
        env=dict(os.environ,DREAM_PG_DSN=urlunsplit(parts._replace(query=urlencode(query))),DREAM_FIXTURE_WAIT='1' if wait else '0',
                 PYTHONDONTWRITEBYTECODE='1',DREAM_MODEL='invalid:must-not-call',DREAM_PROXY='0')
        options={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
        proc=await asyncio.create_subprocess_exec(sys.executable,'-B',str(Path(__file__).parent/'fixtures/task_manager_process.py'),
            str(row['exploration_id']),str(row['token']),env=env,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL,**options)
        self.manager.children[row['exploration_id']]=proc
        return proc

    async def wait_for_fact(self,task_id):
        async with asyncio.timeout(15):
            while not await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact'",task_id):
                await asyncio.sleep(0.05)

    async def wait_for_interrupted(self,task_id,manager=None):
        # Process exit can precede PostgreSQL observing its closed TCP socket,
        # especially on Windows. Reconcile uses the DB lock, not an old PID.
        manager=manager or self.manager
        async with asyncio.timeout(5):
            while (await self.queue.detail(task_id))['execution_state']!='interrupted':
                await manager._reconcile()
                await asyncio.sleep(0.02)

    async def test_real_child_completes_shared_cli_runner_without_llm(self):
        task_id=await self.task(start=True)
        row=await self.manager._claim()
        proc=await self.fixture(row)
        self.assertEqual(await asyncio.wait_for(proc.wait(),15),0)
        self.assertEqual((await self.queue.detail(task_id))['execution_state'],'completed')
        self.assertEqual((await self.queue.detail(task_id))['status'],'achieved')
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal'",task_id),1)

    async def test_real_child_survives_manager_replacement_then_kill_and_resume(self):
        task_id=await self.task(start=True)
        row=await self.manager._claim()
        proc=await self.fixture(row,wait=True)
        await self.wait_for_fact(task_id)
        other=TaskManager(self.pool,max_tasks=1)
        await other._reconcile()
        self.assertEqual((await self.queue.detail(task_id))['execution_state'],'running')
        self.assertIsNone(await other._claim())
        proc.kill();await proc.wait()
        await self.wait_for_interrupted(task_id,other)
        self.assertEqual((await self.queue.detail(task_id))['execution_state'],'interrupted')
        self.assertEqual((await self.queue.enqueue(task_id))['mode'],'resume')
        resumed=await self.fixture(await other._claim())
        self.assertEqual(await asyncio.wait_for(resumed.wait(),15),0)
        self.assertEqual((await self.queue.detail(task_id))['status'],'achieved')
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal'",task_id),1)

    async def test_real_child_shutdown_releases_owner_and_preserves_fact(self):
        task_id=await self.task(start=True)
        proc=await self.fixture(await self.manager._claim(),wait=True)
        await self.wait_for_fact(task_id)
        await self.manager.close_children()
        await self.wait_for_interrupted(task_id)
        self.assertIsNotNone(proc.returncode)
        self.assertEqual((await self.queue.detail(task_id))['execution_state'],'interrupted')
        async with TaskOwner(Store(self.pool,task_id),auxiliary=True): pass
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact'",task_id),1)

    async def test_service_loop_admits_real_child_and_drains_on_shutdown(self):
        self.manager.poll_seconds=0.02
        task_id=await self.task(start=True)
        async def spawn(row):
            return await self.fixture(row,wait=True)
        with patch.object(self.manager,'_spawn',side_effect=spawn) as launcher:
            serving=asyncio.create_task(self.manager.serve())
            try:
                await self.wait_for_fact(task_id)
                self.assertEqual((await self.queue.detail(task_id))['execution_state'],'running')
                launcher.assert_awaited_once()
            finally:
                serving.cancel()
                with self.assertRaises(asyncio.CancelledError): await serving
        await self.wait_for_interrupted(task_id)
        self.assertEqual((await self.queue.detail(task_id))['execution_state'],'interrupted')
        async with TaskOwner(Store(self.pool,task_id),auxiliary=True): pass

    async def test_scheduler_single_leader_and_spawn_failure_is_persisted(self):
        task_id=await self.task(start=True)
        async with self.pool.acquire() as leader:
            await leader.fetchval('SELECT pg_advisory_lock(hashtextextended($1,0))',MANAGER_KEY)
            standby=TaskManager(self.pool,poll_seconds=0.02)
            serving=asyncio.create_task(standby.serve())
            await asyncio.sleep(0.1)
            self.assertEqual((await self.queue.detail(task_id))['execution_state'],'queued')
            serving.cancel()
            with self.assertRaises(asyncio.CancelledError): await serving
            self.manager.conn=leader
            with patch.object(self.manager,'_spawn',new=AsyncMock(side_effect=OSError('fixture'))),self.assertLogs('dream.task_manager',level='ERROR'):
                await self.manager.tick()
            self.assertEqual((await self.queue.detail(task_id))['execution_state'],'failed')
            await leader.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))',MANAGER_KEY)
