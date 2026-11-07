"""Durable manual Reporter/Retester jobs, exclusive task ownership and orphan recovery."""
import asyncio
import logging
import json
from contextvars import ContextVar
from .storage import Store
from .graph_reader import GraphReader,GraphNotFound,_limit,_nonnegative
from .storage.base import validate_id
from .recovery import TaskOwner,TaskBusy,TaskControlConflict
from .config import CONFIG

log=logging.getLogger('dream.operation_jobs')
active_operation=ContextVar('dream_active_operation',default=None)

class BatchReportError(RuntimeError):
    def __init__(self,result):
        self.result=result
        super().__init__(f"{len(result['failed_findings'])} finding report(s) failed; saved reports are retained")


class OperationJobs(GraphReader):
    async def enqueue(self,task_id,kind,finding_id=None,notes='',request_key=None):
        validate_id(task_id,'task_id')
        if kind not in ('report','report_task','retest'):raise ValueError('invalid job kind')
        if kind!='report_task':validate_id(finding_id,'finding_id')
        if not isinstance(notes,str) or len(notes)>4000 or '\x00' in notes:raise ValueError('invalid notes')
        if request_key is not None and (not isinstance(request_key,str) or not 1<=len(request_key)<=128 or '\x00' in request_key):raise ValueError('invalid request_key')
        async with self.pool.acquire() as con,con.transaction():
            await con.fetchval('SELECT pg_advisory_xact_lock(hashtextextended($1,0))',f'dream-manual-job:{task_id}:{kind}:{finding_id}')
            if not await con.fetchval('SELECT EXISTS(SELECT 1 FROM explorations WHERE id=$1 AND NOT conversation_only)',task_id):raise GraphNotFound('task not found')
            if finding_id is not None:
                state=await con.fetchval("SELECT state FROM exploration_nodes WHERE exploration_id=$1 AND id=$2 AND kind='finding'",task_id,finding_id)
                if state is None:raise GraphNotFound('finding not found')
                if kind=='report' and state!='confirmed':raise TaskControlConflict('only confirmed findings can be reported')
            if request_key:
                existing=await con.fetchrow('SELECT * FROM operation_jobs WHERE exploration_id=$1 AND request_key=$2',task_id,request_key)
                if existing:
                    if (existing['kind'],existing['finding_id'],existing['notes'])!=(kind,finding_id,notes):raise TaskControlConflict('request_key already belongs to another request')
                    return {**self.dto(existing),'created':False}
            existing=await con.fetchrow("SELECT * FROM operation_jobs WHERE exploration_id=$1 AND kind=$2 AND finding_id IS NOT DISTINCT FROM $3 AND state IN ('queued','running') ORDER BY id LIMIT 1",task_id,kind,finding_id)
            if existing:return {**self.dto(existing),'created':False}
            role='retester' if kind=='retest' else 'reporter'
            enabled=await con.fetchval('SELECT enabled FROM registry_agents WHERE key=$1',role)
            if enabled is not True:raise TaskControlConflict(f'{role} agent is missing or disabled')
            row=await con.fetchrow('INSERT INTO operation_jobs(exploration_id,finding_id,kind,notes,request_key) VALUES($1,$2,$3,$4,$5) RETURNING *',task_id,finding_id,kind,notes,request_key)
            return {**self.dto(row),'created':True}

    def dto(self,row):
        item=dict(row);item.pop('owner_token',None)
        for key in ('id','exploration_id','finding_id','session_low_id'):
            if item.get(key) is not None:item[key]=str(item[key])
        item['session_ids']=[str(i) for i in item['session_ids']]
        return item

    async def page(self,task_id,*,after_id=0,limit=100):
        _nonnegative(after_id,'after_id');_limit(limit,'limit')
        async with self._snapshot(task_id) as con:rows=await con.fetch('SELECT * FROM operation_jobs WHERE exploration_id=$1 AND id>$2 ORDER BY id LIMIT $3',task_id,after_id,limit+1)
        return {'jobs':[self.dto(r) for r in rows[:limit]],'has_more':len(rows)>limit,'next_after_id':str(rows[limit-1]['id']) if len(rows)>limit else None}

    async def detail(self,task_id,job_id):
        validate_id(job_id,'job_id')
        async with self._snapshot(task_id) as con:
            row=await con.fetchrow('SELECT * FROM operation_jobs WHERE exploration_id=$1 AND id=$2',task_id,job_id)
            if not row:raise GraphNotFound('job not found')
            result=self.dto(row)
            if row['state']=='running':
                ids=await self.sessions(con,row)
                result['session_ids']=[str(i) for i in ids]
            return result

    async def cancel(self,task_id,job_id):
        await self.detail(task_id,job_id)
        async with self.pool.acquire() as con:
            await con.execute("UPDATE operation_jobs SET cancel_requested=true,state=CASE WHEN state='queued' THEN 'cancelled' ELSE state END,finished_at=CASE WHEN state='queued' THEN now() ELSE finished_at END WHERE exploration_id=$1 AND id=$2 AND state IN ('queued','running')",task_id,job_id)
        return await self.detail(task_id,job_id)

    async def sessions(self,con,row):
        return [r['id'] for r in await con.fetch('SELECT id FROM agent_sessions WHERE exploration_id=$1 AND operation_job_id=$2 ORDER BY id',row['exploration_id'],row['id'])]

    async def recover(self,row):
        store=Store(self.pool,row['exploration_id'])
        async with TaskOwner(store,auxiliary=True,allow_paused=True):
            async with store.pool.acquire() as con:
                sessions=await self.sessions(con,row)
                await con.execute("UPDATE agent_sessions SET state='interrupted',log_complete=false,ended_at=now() WHERE id=ANY($1::bigint[]) AND state='running'",sessions)
            if row['kind']=='retest':
                for sid in sessions:await store.finalize_retest(row['finding_id'],sid,'API process was interrupted; no automatic replay.')
            async with store.pool.acquire() as con:
                await con.execute("UPDATE operation_jobs SET state='interrupted',owner_token=NULL,session_ids=$2,error='Previous process interrupted; start a new job explicitly.',finished_at=now() WHERE id=$1 AND state='running'",row['id'],sessions)

    async def run(self,job_id):
        async with self.pool.acquire() as lock:
            key=f'dream-operation-job:{job_id}'
            if not await lock.fetchval('SELECT pg_try_advisory_lock(hashtextextended($1,0))',key):return
            parent=asyncio.current_task()
            lost=False
            def terminated(_):
                nonlocal lost
                lost=True;parent.cancel()
            lock.add_termination_listener(terminated)
            try:
                row=await lock.fetchrow("SELECT * FROM operation_jobs WHERE id=$1 AND state IN ('queued','running')",job_id)
                if not row:return
                if row['state']=='running':
                    await self.recover(row);return
                paused=await lock.fetchval("SELECT state='paused' AND $2::timestamptz<control_requested_at FROM task_executions WHERE exploration_id=$1",row['exploration_id'],row['created_at'])
                if paused:return
                store=Store(self.pool,row['exploration_id'])
                async with TaskOwner(store,auxiliary=True,allow_paused=True) as owner:
                    async with store.pool.acquire() as con:
                        await con.fetchval("SELECT pg_advisory_xact_lock(hashtextextended('dream-operation-admission:v1',0))")
                        limit=await con.fetchval('SELECT operations FROM execution_limits WHERE singleton') or CONFIG.max_operations
                        if await con.fetchval("SELECT count(*) FROM operation_jobs WHERE state='running'")>=limit:return
                        low=await con.fetchval('SELECT COALESCE(max(id),0) FROM agent_sessions WHERE exploration_id=$1',store.exp_id)
                        row=await con.fetchrow("UPDATE operation_jobs SET state='running',started_at=now(),owner_token=$2,session_low_id=$3 WHERE id=$1 AND state='queued' AND NOT cancel_requested RETURNING *",job_id,owner.token,low)
                    if not row:return
                    state,error,result='interrupted','API process interrupted',{}
                    context_token=active_operation.set(job_id)
                    try:task=asyncio.create_task(self.execute(store,row))
                    finally:active_operation.reset(context_token)
                    async def watch():
                        while not task.done():
                            await asyncio.sleep(0.1)
                            async with self.pool.acquire() as con:cancel=await con.fetchval('SELECT cancel_requested FROM operation_jobs WHERE id=$1',job_id)
                            if cancel and not task.cancelling():task.cancel()
                    watcher=asyncio.create_task(watch())
                    def watcher_done(finished):
                        if not finished.cancelled() and finished.exception() is not None and not task.done() and not task.cancelling():task.cancel()
                    watcher.add_done_callback(watcher_done)
                    try:
                        async with asyncio.timeout(CONFIG.operation_timeout_seconds):result=await task
                        state,error='completed',None
                    except asyncio.CancelledError:
                        async with self.pool.acquire() as con:cancel=await con.fetchval('SELECT cancel_requested FROM operation_jobs WHERE id=$1',job_id)
                        if cancel:state,error='cancelled','Cancelled by operator'
                        else:raise
                    except Exception as failure:
                        state,error='failed',f'{type(failure).__name__}: {str(failure)[:1000]}'
                        async with self.pool.acquire() as con:
                            result=getattr(failure,'result',None) or await con.fetchval('SELECT result FROM operation_jobs WHERE id=$1',job_id) or {}
                        log.exception('operation job #%s failed',job_id)
                    finally:
                        task.cancel();watcher.cancel()
                        await asyncio.gather(task,watcher,return_exceptions=True)
                        async with self.pool.acquire() as con:
                            ids=await self.sessions(con,row)
                            await con.execute("UPDATE operation_jobs SET state=$3,error=$4,result=$5,session_ids=$6,finished_at=now() WHERE id=$1 AND owner_token=$2 AND state='running'",job_id,owner.token,state,error,json.loads(json.dumps(result,default=str)),ids)
            except TaskBusy:return # Queue stays queued while the task Engine owns the task.
            finally:
                if not lost:
                    lock.remove_termination_listener(terminated)
                    await lock.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))',key)

    async def execute(self,store,row):
        if row['kind']=='retest':
            from .engine import Engine
            from .tools import default_domain_tools
            result=await Engine(store,'',default_domain_tools).retest(row['finding_id'],row['notes'])
            latest=result[0] if result else None
            if latest and latest['conclusion']=='cannot_confirm' and not latest['finalized']:raise RuntimeError('Retest did not finalize')
            async with store.pool.acquire() as con:
                state=await con.fetchval("SELECT state FROM agent_sessions WHERE exploration_id=$1 AND node_id=$2 AND agent='retester' AND id>$3 ORDER BY id DESC LIMIT 1",store.exp_id,row['finding_id'],row['session_low_id'] or 0)
            if state!='completed':raise RuntimeError('Retester did not complete successfully; its inconclusive verdict is retained')
            return {'retests':result}
        from .reporter import synthesize_finding_report
        ids=[row['finding_id']] if row['kind']=='report' else await store.confirmed_finding_ids()
        saved=[];failed=[]
        for fid in ids:
            try:
                await synthesize_finding_report(store,fid,row['notes']);saved.append(str(fid))
            except Exception:failed.append(str(fid))
            progress={'saved_findings':saved,'failed_findings':failed,'total':len(ids)}
            async with store.pool.acquire() as con:await con.execute('UPDATE operation_jobs SET result=$2 WHERE id=$1',row['id'],progress)
        result={'saved_findings':saved,'failed_findings':failed,'total':len(ids)}
        if failed:raise BatchReportError(result)
        return result


async def _service(pool):
    jobs=OperationJobs(pool);active={};cursor=0
    # Each runner reserves a job lock and a task-owner connection. Leave room
    # for its SQL/callbacks and HTTP readers even when a higher global cap is set.
    local_limit=min(CONFIG.max_operations,max(1,(pool.get_max_size()-2)//3))
    try:
        while True:
            for jid,task in list(active.items()):
                if task.done():
                    try:task.result()
                    except asyncio.CancelledError:pass
                    except Exception:log.exception('operation job processor failed')
                    del active[jid]
            if len(active)<local_limit:
                async with pool.acquire() as con:ids=await con.fetch("SELECT id FROM operation_jobs WHERE state IN ('queued','running') AND id>$1 ORDER BY id LIMIT 50",cursor)
                if not ids:cursor=0
                for row in ids:
                    if len(active)>=local_limit:break
                    cursor=row['id']
                    if row['id'] not in active:active[row['id']]=asyncio.create_task(jobs.run(row['id']))
            await asyncio.sleep(0.25)
    finally:
        for task in active.values():task.cancel()
        await asyncio.gather(*active.values(),return_exceptions=True)


async def service(pool):
    while True:
        try:await _service(pool)
        except asyncio.CancelledError:raise
        except Exception:
            log.exception('operation scheduler failed; persisted jobs will be reconciled')
            await asyncio.sleep(1)
