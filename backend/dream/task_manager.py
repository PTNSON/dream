"""Persistent FIFO admission and one isolated Python process per admitted task."""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import uuid
from contextlib import asynccontextmanager

from .config import CONFIG
from .recovery import TaskBusy, RecoveryRequired
from .storage.base import validate_id

log = logging.getLogger('dream.task_manager')
MANAGER_KEY = 'dream-task-manager:v1'


def job_key(task_id):
    return f'dream-task-execution:{task_id}'


def validate_workers(workers):
    if type(workers) is not int or not 1 <= workers <= 32:
        raise ValueError('workers must be an integer from 1 to 32')


class TaskQueue:
    def __init__(self, pool):
        self.pool = pool

    async def create(self, goal, description='', *, workers=None, start=False, source_task_ids=None,
                     company_ids=None, seed_first_intent=False, asset_mode='reuse'):
        workers = CONFIG.workers if workers is None else workers
        validate_workers(workers)
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 100000 or '\x00' in goal:
            raise ValueError('goal must contain 1..100000 characters without NUL')
        if not isinstance(description, str) or len(description) > 100000 or '\x00' in description:
            raise ValueError('description must contain at most 100000 characters without NUL')
        async with self.pool.acquire() as con, con.transaction():
            task_id = await con.fetchval('INSERT INTO explorations(goal,description) VALUES($1,$2) RETURNING id', goal, description)
            from .storage.sources import insert_sources
            await insert_sources(con, task_id, source_task_ids)
            from .storage.companies import insert_task_companies
            await insert_task_companies(con, task_id, None if asset_mode == 'fresh' else company_ids)
            if asset_mode == 'fresh':
                await con.execute(
                    "INSERT INTO task_scope(exploration_id,kind,value,source) "
                    "VALUES($1,'asset_mode','fresh','manual') ON CONFLICT DO NOTHING", task_id)
            await con.execute("INSERT INTO exploration_nodes(exploration_id,kind,payload,state) VALUES($1,'begin',$2,'open')",
                              task_id, {'goal': goal})
            if seed_first_intent:
                await con.execute(
                    "INSERT INTO exploration_nodes(exploration_id,kind,payload,state,priority) "
                    "VALUES($1,'intent',$2,'open',100)", task_id,
                    {"summary": "Complete the task objective: " + goal, "asset_ids": [],
                     "seed_first_intent": True})
            await con.execute("INSERT INTO task_executions(exploration_id,state,mode,workers) VALUES($1,'draft','bootstrap',$2)", task_id, workers)
            if start:
                await self._enqueue(con, task_id, workers)
        return await self.detail(task_id)

    async def _enqueue(self, con, task_id, workers, *, resume_paused=False):
        task = await con.fetchrow('SELECT status,conversation_only FROM explorations WHERE id=$1 FOR UPDATE', task_id)
        if not task or task['conversation_only']:
            raise ValueError('task not found')
        if task['status'] != 'open':
            raise RecoveryRequired('terminal tasks cannot be started or resumed')
        old = await con.fetchrow('SELECT * FROM task_executions WHERE exploration_id=$1 FOR UPDATE', task_id)
        if old and (old['state'] == 'paused' or old['control_action']):
            if not (resume_paused and old['state'] == 'paused'):
                from .recovery import TaskControlConflict
                raise TaskControlConflict('task is paused or still stopping; use Resume after pause is acknowledged')
        if old and old['state'] in ('queued', 'running'):
            return  # Preserve mode, workers, token and FIFO position on repeated Start.
        workers = workers if workers is not None else (old['workers'] if old else CONFIG.workers)
        validate_workers(workers)
        if not await con.fetchval('SELECT pg_try_advisory_xact_lock(hashtextextended($1,0))', f'dream-task-owner:{task_id}'):
            raise TaskBusy('task is already owned by another process')
        runtime = await con.fetchrow('SELECT version,phase,workdir FROM task_runtime WHERE exploration_id=$1', task_id)
        mode = 'bootstrap'
        if not runtime or (runtime['version'] == 0 and runtime['phase'] == 'legacy'):
            if await con.fetchval("SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 "
                                  "AND kind<>'begin' AND NOT (kind='intent' AND payload->>'seed_first_intent'='true'))", task_id):
                raise RecoveryRequired('legacy task has graph data without a durable ready run; bootstrap is unsafe')
        if runtime and not (runtime['version'] == 0 and runtime['phase'] == 'legacy'):
            if runtime['version'] != 1 or runtime['phase'] != 'ready':
                raise RecoveryRequired('unfinished initialization or legacy task cannot be resumed')
            if runtime['workdir'] != os.path.abspath(CONFIG.command_workdir):
                raise RecoveryRequired('resume requires the original mounted workdir')
            mode = 'resume'
        await con.execute(
            "INSERT INTO task_executions(exploration_id,state,mode,workers) VALUES($1,'queued',$2,$3) "
            "ON CONFLICT(exploration_id) DO UPDATE SET ticket=EXCLUDED.ticket,state='queued',mode=$2,workers=$3,"
            # Keep started_at (the first-ever start) across Resume so the runtime clock continues
            # instead of resetting; it is display-only (deadlines use task_runtime, kept durable).
            'token=NULL,queued_at=clock_timestamp(),ended_at=NULL,error=NULL, '
            'control_action=NULL,control_reason=NULL,control_requested_at=NULL,control_ack_at=NULL', task_id, mode, workers)

    async def enqueue(self, task_id, *, workers=None):
        validate_id(task_id, 'task_id')
        await self._normalize_initialization(task_id)
        if workers is not None:
            validate_workers(workers)
        async with self.pool.acquire() as con, con.transaction():
            await self._enqueue(con, task_id, workers)
        return await self.detail(task_id)

    async def _normalize_initialization(self,task_id):
        async with self.pool.acquire() as con:
            row=await con.fetchrow("SELECT e.goal,e.description,r.workdir FROM explorations e JOIN task_runtime r ON r.exploration_id=e.id WHERE e.id=$1 AND e.status='open' AND r.version=1 AND r.phase='initializing'",task_id)
        if not row:return
        if row['workdir']!=os.path.abspath(CONFIG.command_workdir):raise RecoveryRequired('workdir changed; restore the original artifacts before resume')
        async with self.pool.acquire() as lock:
            key=job_key(task_id)
            if not await lock.fetchval('SELECT pg_try_advisory_lock(hashtextextended($1,0))',key):return
            try:
                from .storage import Store
                from .recovery import TaskOwner
                from .main import finish_interrupted_initialization
                store=Store(self.pool,task_id)
                async with TaskOwner(store,auxiliary=True,allow_paused=True) as owner:
                    await finish_interrupted_initialization(store,row['goal'],row['description'])
                    await owner.mark_ready()
                    async with store.pool.acquire() as con:
                        await con.execute("UPDATE task_executions SET state='interrupted',ended_at=now() WHERE exploration_id=$1 AND state='running' AND control_action IS NULL",task_id)
            finally:await lock.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))',key)

    async def cancel_queued(self, task_id):
        validate_id(task_id, 'task_id')
        async with self.pool.acquire() as con:
            row = await con.fetchrow("UPDATE task_executions SET state='cancelled',ended_at=clock_timestamp() "
                                     "WHERE exploration_id=$1 AND state='queued' RETURNING exploration_id", task_id)
        if not row:
            raise ValueError('only a queued task can be removed from the queue')
        return await self.detail(task_id)

    async def control(self, task_id, action, reason=''):
        from .task_control import request_control
        await request_control(self.pool, task_id, action, reason)
        return await self.detail(task_id)

    async def resume(self, task_id, *, workers=None):
        from .recovery import TaskControlConflict
        validate_id(task_id, 'task_id')
        if workers is not None:
            validate_workers(workers)
        # A forced termination during initialization may prevent its cancellation
        # handler from normalizing saved goals. Finish that metadata-only step
        # under ownership, without rerunning the Goals agent.
        await self._normalize_initialization(task_id)
        async with self.pool.acquire() as con, con.transaction():
            # Same lock order as Pause/Stop and Start.
            await con.fetchrow('SELECT id FROM explorations WHERE id=$1 FOR UPDATE', task_id)
            state = await con.fetchval('SELECT state FROM task_executions WHERE exploration_id=$1 FOR UPDATE', task_id)
            if state != 'paused':
                raise TaskControlConflict('only an acknowledged paused task can be resumed')
            # A user Pause starts a fresh Worker run on Resume, but the
            # transcript and task-level deadline remain durable. Crash recovery
            # through Start still keeps the original intent clock.
            await con.execute(
                "UPDATE exploration_nodes SET run_started_at=NULL,run_deadline_at=NULL "
                "WHERE exploration_id=$1 AND kind='intent' AND state='open' "
                "AND payload->>'_resume_pending'='true'", task_id)
            await self._enqueue(con, task_id, workers, resume_paused=True)
        return await self.detail(task_id)

    async def detail(self, task_id):
        validate_id(task_id, 'task_id')
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                'SELECT e.id,e.goal,e.description,e.status,e.created_at,q.state AS admission_state,'
                "CASE WHEN q.state='running' AND q.control_action='pause' THEN 'pausing' "
                "WHEN q.state='running' AND q.control_action='stop' THEN 'stopping' ELSE q.state END AS execution_state,q.mode,q.workers,"
                'q.control_action,q.control_reason,q.control_requested_at,q.control_ack_at,'
                'q.ticket,q.queued_at,q.started_at,q.ended_at,q.error,r.run_state,r.phase,r.deadline_at,'
                "CASE WHEN q.state='queued' THEN (SELECT count(*)+1 FROM task_executions p WHERE p.state='queued' AND p.ticket<q.ticket) END AS queue_position "
                'FROM explorations e LEFT JOIN task_executions q ON q.exploration_id=e.id '
                'LEFT JOIN task_runtime r ON r.exploration_id=e.id WHERE e.id=$1 AND NOT e.conversation_only', task_id)
        if not row:
            raise ValueError('task not found')
        result = dict(row)
        from .storage import Store
        result['source_task_ids'] = [str(s['source_task_id']) for s in await Store(self.pool, task_id).source_tasks()]
        return result


class TaskManager:
    """Only the holder of a dedicated PG connection lock may reconcile/admit jobs.

    A child holds a second per-job lock until its final write. A new manager adopts
    live children by observing this lock; a missing lock means interrupted, never
    an automatic replay of an uncertain tool or half-finished Goals invocation.
    """
    def __init__(self, pool, *, max_tasks=1, poll_seconds=0.5, shutdown_seconds=12):
        if type(max_tasks) is not int or not 1 <= max_tasks <= 32:
            raise ValueError('max_tasks must be an integer from 1 to 32')
        self.pool, self.max_tasks = pool, max_tasks
        self.poll_seconds, self.shutdown_seconds = poll_seconds, shutdown_seconds
        self.children = {}
        self.conn = None

    async def _claim(self):
        async with self.pool.acquire() as con, con.transaction():
            # Serialize the brief old/new-leader overlap if the dedicated owner
            # connection dies while an admission transaction is still in flight.
            await con.fetchval("SELECT pg_advisory_xact_lock(hashtextextended('dream-task-admission:v1',0))")
            limit=await con.fetchval('SELECT tasks FROM execution_limits WHERE singleton') or self.max_tasks
            if await con.fetchval("SELECT count(*) FROM task_executions WHERE state='running'") >= limit:
                return None
            # A temporarily busy task stays in its original FIFO position. Other
            # queued tasks can run rather than wait for an auxiliary Reporter/chat.
            rows = await con.fetch("SELECT * FROM task_executions WHERE state='queued' ORDER BY ticket FOR UPDATE SKIP LOCKED LIMIT 100")
            for row in rows:
                task_id = row['exploration_id']
                if not await con.fetchval('SELECT pg_try_advisory_xact_lock(hashtextextended($1,0))', f'dream-task-owner:{task_id}'):
                    continue
                if await con.fetchval('SELECT status FROM explorations WHERE id=$1', task_id) != 'open':
                    await con.execute("UPDATE task_executions SET state='completed',ended_at=clock_timestamp() WHERE exploration_id=$1", task_id)
                    continue
                return dict(await con.fetchrow("UPDATE task_executions SET state='running',token=$2,started_at=COALESCE(started_at,clock_timestamp()),ended_at=NULL,error=NULL "
                    'WHERE exploration_id=$1 RETURNING *', task_id, uuid.uuid4()))
        return None

    async def _reconcile(self):
        async with self.pool.acquire() as con, con.transaction():
            rows = await con.fetch("SELECT exploration_id,token,control_action,extract(epoch FROM clock_timestamp()-control_requested_at) AS control_age "
                                   "FROM task_executions WHERE state='running' ORDER BY ticket FOR UPDATE")
            for row in rows:
                task_id = row['exploration_id']
                local = self.children.get(task_id)
                if row['control_action']:
                    if local and local.returncode is None and row['control_age'] > self.shutdown_seconds:
                        try:
                            if os.name == 'nt': local.kill()
                            else: os.killpg(local.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    from .task_control import settle_control
                    await settle_control(con, task_id)
                    continue
                if local and local.returncode is None:
                    continue
                if not await con.fetchval('SELECT pg_try_advisory_xact_lock(hashtextextended($1,0))', job_key(task_id)):
                    continue  # Another manager's child is still alive. Do not respawn it.
                if not await con.fetchval('SELECT pg_try_advisory_xact_lock(hashtextextended($1,0))', f'dream-task-owner:{task_id}'):
                    continue  # A direct CLI run owns an admission slot too.
                status = await con.fetchval('SELECT status FROM explorations WHERE id=$1', task_id)
                if status == 'open' and await con.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM task_directives WHERE exploration_id=$1 AND state='pending' AND resume_requested) "
                    "AND EXISTS(SELECT 1 FROM task_runtime WHERE exploration_id=$1 AND version=1 AND phase='ready' "
                    "AND (deadline_at IS NULL OR deadline_at>clock_timestamp()))", task_id):
                    # An explicit operator request can race with the previous
                    # Engine's final shutdown. Admit it once that owner is gone.
                    await con.execute("UPDATE task_executions SET state='queued',mode='resume',token=NULL, "
                        "ticket=nextval(pg_get_serial_sequence('task_executions','ticket')),queued_at=clock_timestamp(), "
                        "ended_at=NULL,error=NULL WHERE exploration_id=$1", task_id)
                    continue
                await con.execute("UPDATE task_executions SET state=$2,ended_at=clock_timestamp(),error=$3 WHERE exploration_id=$1",
                    task_id, 'completed' if status != 'open' else 'interrupted',
                    None if status != 'open' else 'Task process exited before recording its result; explicitly Start to resume.')
        for task_id, proc in list(self.children.items()):
            if proc.returncode is not None:
                await proc.wait()
                del self.children[task_id]

    async def _spawn(self, row):
        task_id = row['exploration_id']
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        # Distinct proxy listeners/CA directories; keep the original workdir for
        # durable resume (Engine already confines artifacts to workdir/exp<ID>).
        env['DREAM_PROXY_PORT'] = '0'
        env['DREAM_PROXY_CONFDIR'] = str(Path(CONFIG.proxy_confdir).resolve() / f'exp{task_id}')
        options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
        spawn = asyncio.create_task(asyncio.create_subprocess_exec(
            sys.executable, '-B', '-m', 'dream.task_process', str(task_id), str(row['token']),
            env=env, stdin=asyncio.subprocess.DEVNULL, **options))
        try:
            proc = await asyncio.shield(spawn)
        except asyncio.CancelledError:
            self.children[task_id] = await spawn
            raise
        self.children[task_id] = proc
        log.info('task #%s admitted (%s); pid=%s', task_id, row['mode'], proc.pid)

    async def tick(self):
        if self.conn is None or self.conn.is_closed():
            raise RuntimeError('manager ownership connection lost')
        await self.conn.fetchval('SELECT 1')
        await self._reconcile()
        while (row := await self._claim()) is not None:
            try:
                await self._spawn(row)
            except OSError:
                log.exception('could not start task #%s', row['exploration_id'])
                async with self.pool.acquire() as con:
                    await con.execute("UPDATE task_executions SET state='failed',ended_at=clock_timestamp(),error='Could not create task process' "
                                      'WHERE exploration_id=$1 AND token=$2', row['exploration_id'], row['token'])

    async def close_children(self):
        children = list(self.children.values())
        for proc in children:
            if proc.returncode is None:
                try:
                    if os.name == 'nt': proc.terminate()  # Child's kill-on-close Job contains its descendants.
                    else: os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        try:
            async with asyncio.timeout(self.shutdown_seconds):
                await asyncio.gather(*(proc.wait() for proc in children))
        except TimeoutError:
            for proc in children:
                try:
                    if os.name == 'nt':
                        if proc.returncode is None: proc.kill()
                    else: os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            await asyncio.gather(*(proc.wait() for proc in children))
        self.children.clear()

    async def serve(self):
        """Standby API processes compete for one lock; shutdown drains owned children."""
        try:
            while True:
                async with self.pool.acquire() as con:
                    locked = await con.fetchval('SELECT pg_try_advisory_lock(hashtextextended($1,0))', MANAGER_KEY)
                    if locked:
                        self.conn = con
                        try:
                            while True:
                                await self.tick()
                                await asyncio.sleep(self.poll_seconds)
                        finally:
                            await self.close_children()
                            if not con.is_closed():
                                await self._reconcile()
                            self.conn = None
                            if not con.is_closed():
                                await con.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))', MANAGER_KEY)
                await asyncio.sleep(self.poll_seconds)
        finally:
            await self.close_children()


async def service(pool, *, max_tasks=1):
    while True:
        try:
            await TaskManager(pool, max_tasks=max_tasks).serve()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception('task manager interrupted; retrying admission service')
            await asyncio.sleep(1)


@asynccontextmanager
async def direct_admission(pool,task_id,workers,*,resume=False):
    """CLI shares the managed admission cap without losing its interactive console."""
    validate_workers(workers);token=uuid.uuid4()
    async with pool.acquire() as lock:
        key=job_key(task_id)
        if not await lock.fetchval('SELECT pg_try_advisory_lock(hashtextextended($1,0))',key):raise TaskBusy('task already has a process')
        parent=asyncio.current_task();lost=False
        def terminated(_):
            nonlocal lost
            lost=True
            if not parent.cancelling():parent.cancel()
        lock.add_termination_listener(terminated)
        reserved=False
        try:
            await TaskManager(pool,max_tasks=CONFIG.max_tasks)._reconcile()
            async with lock.transaction():
                await lock.fetchval("SELECT pg_advisory_xact_lock(hashtextextended('dream-task-admission:v1',0))")
                old=await lock.fetchrow('SELECT state,control_action FROM task_executions WHERE exploration_id=$1 FOR UPDATE',task_id)
                if old and (old['state'] in ('queued','paused') or old['control_action']):raise TaskBusy('task is queued/paused/stopping; use its API control')
                if old and old['state']=='running':
                    free=await lock.fetchval('SELECT pg_try_advisory_xact_lock(hashtextextended($1,0))',f'dream-task-owner:{task_id}')
                    if not resume or not free:raise TaskBusy('task already has a live owner')
                count=await lock.fetchval("SELECT count(*) FROM task_executions WHERE state='running' AND exploration_id<>$1",task_id)
                limit=await lock.fetchval('SELECT tasks FROM execution_limits WHERE singleton') or CONFIG.max_tasks
                if count>=limit:raise TaskBusy('task concurrency limit reached; use API Start to wait in the persistent queue')
                await lock.execute("INSERT INTO task_executions(exploration_id,state,mode,workers,token,started_at) VALUES($1,'running',$2,$3,$4,now()) ON CONFLICT(exploration_id) DO UPDATE SET state='running',mode=$2,workers=$3,token=$4,started_at=COALESCE(task_executions.started_at,now()),ended_at=NULL,error=NULL,control_action=NULL,control_ack_at=NULL",task_id,'resume' if resume else 'bootstrap',workers,token)
                reserved=True
            yield token
        finally:
            if reserved:
                async with pool.acquire() as con:
                    await con.execute("UPDATE task_executions SET state=CASE WHEN (SELECT status FROM explorations WHERE id=$1)='open' THEN 'interrupted' ELSE 'completed' END,ended_at=now() WHERE exploration_id=$1 AND token=$2 AND control_action IS NULL",task_id,token)
            if not lost:
                lock.remove_termination_listener(terminated)
                await lock.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))',key)
