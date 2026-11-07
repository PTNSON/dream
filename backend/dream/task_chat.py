"""Durable MainAgent turns independent of the task's Engine ownership/process."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
import logging
from time import monotonic
import uuid

from langchain_core.messages import HumanMessage

from .storage import Store
from .storage.base import validate_id, scrub
from .registry import Registry
from .recovery import TaskBusy, OwnershipLost, worker_resume_input
from .graph_reader import GraphNotFound, _limit, _nonnegative

log = logging.getLogger('dream.task_chat')
active_turn = ContextVar('dream_mainagent_turn', default=None)


def dto(row):
    item = dict(row)
    for key in ('id','exploration_id','conversation_id','session_id'):
        if item.get(key) is not None:
            item[key] = str(item[key])
    item.pop('token', None)
    return item


class _TurnPool:
    """Fence checkpoints/tools/logging after connection loss or turn replacement."""
    def __init__(self, pool, connection, turn_id, token):
        self.raw_pool, self.connection, self.turn_id, self.token = pool, connection, turn_id, token
        self.closed = False

    def live(self):
        return not self.closed and not self.connection.is_closed()

    @asynccontextmanager
    async def acquire(self, **kwargs):
        if not self.live():
            raise OwnershipLost('MainAgent turn lost its execution lock')
        async with self.raw_pool.acquire(**kwargs) as con, con.transaction():
            valid = await con.fetchval("SELECT id FROM task_chat_turns WHERE id=$1 AND token=$2 AND state='running' FOR SHARE", self.turn_id, self.token)
            if not valid or not self.live():
                raise OwnershipLost('MainAgent turn is no longer owned')
            yield con


class TaskChat:
    def __init__(self, pool):
        self.pool = pool

    async def _task(self, con, task_id):
        validate_id(task_id, 'task_id')
        if not await con.fetchval('SELECT id FROM explorations WHERE id=$1 AND NOT conversation_only', task_id):
            raise GraphNotFound('task not found')

    async def create(self, task_id, title='MainAgent'):
        if not isinstance(title,str) or not title.strip() or len(title)>200 or '\x00' in title:
            raise ValueError('title must contain 1..200 characters without NUL')
        async with self.pool.acquire() as con:
            await self._task(con, task_id)
            return dto(await con.fetchrow('INSERT INTO task_chat_conversations(exploration_id,title) VALUES($1,$2) RETURNING *',task_id,title.strip()))

    async def conversations(self, task_id, *, after_id=0, limit=100):
        _nonnegative(after_id,'after_id'); _limit(limit,'limit',100)
        async with self.pool.acquire() as con:
            await self._task(con,task_id)
            rows = await con.fetch('SELECT * FROM task_chat_conversations WHERE exploration_id=$1 AND id>$2 ORDER BY id LIMIT $3',task_id,after_id,limit+1)
        return self._page(rows,limit,'conversations')

    def _page(self, rows, limit, key):
        items = [dto(r) for r in rows[:limit]]
        return {key:items, 'has_more':len(rows)>limit, 'next_after_id':items[-1]['id'] if len(rows)>limit else None}

    async def history(self, task_id, conversation_id, *, after_id=0, limit=100):
        validate_id(conversation_id,'conversation_id');_nonnegative(after_id,'after_id');_limit(limit,'limit',100)
        async with self.pool.acquire() as con:
            await self._task(con,task_id)
            if not await con.fetchval('SELECT id FROM task_chat_conversations WHERE exploration_id=$1 AND id=$2',task_id,conversation_id):
                raise GraphNotFound('conversation not found in this task')
            rows = await con.fetch('SELECT * FROM task_chat_turns WHERE exploration_id=$1 AND conversation_id=$2 AND id>$3 ORDER BY id LIMIT $4',task_id,conversation_id,after_id,limit+1)
        return self._page(rows,limit,'turns')

    async def send(self, task_id, conversation_id, message, request_key=None):
        validate_id(conversation_id,'conversation_id')
        if not isinstance(message,str) or not message.strip() or len(message)>64000 or '\x00' in message:
            raise ValueError('message must contain 1..64000 characters without NUL')
        if request_key is not None and (not isinstance(request_key,str) or not 1<=len(request_key)<=128 or '\x00' in request_key):
            raise ValueError('request_key must contain 1..128 characters without NUL')
        async with self.pool.acquire() as con, con.transaction():
            await self._task(con,task_id)
            await con.fetchval('SELECT id FROM explorations WHERE id=$1 FOR UPDATE',task_id)
            if not await con.fetchval('SELECT id FROM task_chat_conversations WHERE exploration_id=$1 AND id=$2',task_id,conversation_id):
                raise GraphNotFound('conversation not found in this task')
            if request_key:
                old = await con.fetchrow('SELECT * FROM task_chat_turns WHERE exploration_id=$1 AND request_key=$2',task_id,request_key)
                if old:
                    if old['message'] != message or old['conversation_id'] != conversation_id:
                        raise TaskBusy('request_key was already used for another message')
                    return dto(old)
            if await con.fetchval("SELECT EXISTS(SELECT 1 FROM task_chat_turns WHERE exploration_id=$1 AND state IN ('queued','running'))",task_id):
                raise TaskBusy('MainAgent is already processing a turn for this task')
            return dto(await con.fetchrow('INSERT INTO task_chat_turns(exploration_id,conversation_id,message,request_key) VALUES($1,$2,$3,$4) RETURNING *',task_id,conversation_id,message,request_key))

    async def status(self, task_id):
        async with self.pool.acquire() as con:
            await self._task(con,task_id)
            row = await con.fetchrow("SELECT * FROM task_chat_turns WHERE exploration_id=$1 AND state IN ('queued','running')",task_id)
        return {'running':row is not None, 'turn':dto(row) if row else None}

    async def cancel(self, task_id):
        async with self.pool.acquire() as con:
            await self._task(con,task_id)
            row = await con.fetchrow("UPDATE task_chat_turns SET cancel_requested=true, state=CASE WHEN state='queued' THEN 'cancelled' ELSE state END, ended_at=CASE WHEN state='queued' THEN now() ELSE ended_at END WHERE exploration_id=$1 AND state IN ('queued','running') RETURNING *",task_id)
        return {'turn':dto(row) if row else None, 'status':'stopping' if row and row['state']=='running' else 'idle'}

    async def _monitor(self, con, row, token, parent):
        try:
            while True:
                await asyncio.sleep(0.2)
                current = await con.fetchrow('SELECT token,state,cancel_requested FROM task_chat_turns WHERE id=$1',row['id'])
                if not current or current['token'] != token or current['state'] != 'running' or current['cancel_requested']:
                    parent.cancel(); return
        except Exception:
            parent.cancel()

    async def run(self, turn_id):
        validate_id(turn_id,'turn_id')
        async with self.pool.acquire() as lock:
            row = await lock.fetchrow('SELECT * FROM task_chat_turns WHERE id=$1',turn_id)
            if not row or row['state'] not in ('queued','running'):
                return False
            key = f"dream-mainagent:{row['exploration_id']}"
            if not await lock.fetchval('SELECT pg_try_advisory_lock(hashtextextended($1,0))',key):
                return False
            slot = None
            try:
                if row['state']=='running':
                    # The missing advisory lock proves the former runner is gone.
                    await lock.execute("UPDATE task_chat_turns SET state='interrupted',token=NULL,error='MainAgent process interrupted; send a new message to continue',ended_at=now() WHERE id=$1 AND state='running'",turn_id)
                    await lock.execute("UPDATE agent_sessions SET state='interrupted',log_complete=false,ended_at=now() WHERE exploration_id=$1 AND agent='mainagent' AND phase=$2 AND state='running'",row['exploration_id'],f'mainagent:turn:{turn_id}')
                    return True
                from .config import CONFIG
                limit = await lock.fetchval('SELECT operations FROM execution_limits WHERE singleton') or CONFIG.max_operations
                for i in range(limit):
                    candidate = f'dream-mainagent-slot:{i}'
                    if await lock.fetchval('SELECT pg_try_advisory_lock(hashtextextended($1,0))',candidate):
                        slot = candidate; break
                if slot is None:
                    return False
                token = uuid.uuid4()
                row = await lock.fetchrow("UPDATE task_chat_turns SET state='running',token=$2,started_at=now() WHERE id=$1 AND state='queued' AND NOT cancel_requested RETURNING *",turn_id,token)
                if not row:
                    return False
                await self._execute(lock,row,token)
                return True
            finally:
                if not lock.is_closed():
                    if slot:
                        await lock.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))',slot)
                    await lock.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))',key)

    async def _execute(self, lock, row, token):
        from .agents.mainagent import build_mainagent
        from .agent_logging import invoke_agent
        from .execution import RunControl, execution_scope
        fenced = _TurnPool(self.pool,lock,row['id'],token)
        store = Store(fenced,row['exploration_id'])
        parent = asyncio.current_task()
        monitor = asyncio.create_task(self._monitor(lock,row,token,parent))
        state, reply, error, sessions = 'failed', None, None, []
        control = RunControl(owner_guard=fenced.live)
        context_token = active_turn.set(row['id'])
        try:
            cfg = await Registry(self.pool).get('mainagent')
            control.deadline = monotonic()+cfg['run_seconds'] if cfg['run_seconds'] else None
            agent = await build_mainagent(store)
            config = {'configurable':{'thread_id':f"mainagent-{row['conversation_id']}"},'recursion_limit':cfg['max_turns']}
            snapshot = await agent.aget_state(config)
            inputs = worker_resume_input(snapshot.values.get('messages',[]))
            inputs['messages'][-1] = HumanMessage(row['message'])
            with execution_scope(control):
                async with asyncio.timeout_at(control.deadline):
                    result = await invoke_agent(agent,inputs,store=store,role='mainagent',phase=f"mainagent:turn:{row['id']}",config=config,durability='sync',on_session=sessions.append)
            messages = result.get('messages',[])
            reply = messages[-1].content if messages else ''
            state = 'completed'
        except (asyncio.CancelledError,TimeoutError):
            state, error = 'interrupted', 'MainAgent turn cancelled or timed out; committed directives/results are preserved'
            # Service shutdown cancellation must still release the DB lock.
        except Exception as failure:
            error = f'{type(failure).__name__}: {str(failure)[:500]}'
            log.exception('MainAgent turn #%s failed',row['id'])
        finally:
            active_turn.reset(context_token)
            control.stopped = True
            monitor.cancel()
            await asyncio.gather(monitor,return_exceptions=True)
            fenced.closed = True
            async with asyncio.timeout(5):
                async with self.pool.acquire() as con:
                    await con.execute("UPDATE task_chat_turns SET state=$3,reply=$4,error=$5,session_id=$6,ended_at=now(),token=NULL WHERE id=$1 AND token=$2 AND state='running'",row['id'],token,state,scrub(reply),scrub(error),sessions[0] if sessions else None)


async def _service(pool, status):
    runner, active = TaskChat(pool), {}
    capacity = max(1,(pool.get_max_size()-2)//3)
    cursor = 0
    try:
        while True:
            for key, task in list(active.items()):
                if task.done():
                    try:
                        task.result()
                    except asyncio.CancelledError:
                        pass
                    except Exception:
                        log.exception('MainAgent turn runner failed; persisted turns will be reconciled')
                    del active[key]
            async with asyncio.timeout(5):
                async with pool.acquire() as con:
                    rows = await con.fetch("SELECT id FROM task_chat_turns WHERE state IN ('queued','running') AND id>$1 ORDER BY id LIMIT 100",cursor)
            status['state'] = 'running'
            cursor = rows[-1]['id'] if len(rows)==100 else 0
            for row in rows:
                if row['id'] not in active and len(active)<capacity:
                    active[row['id']] = asyncio.create_task(runner.run(row['id']))
            await asyncio.sleep(0.25)
    except Exception:
        status['state'] = 'retrying'
        raise
    finally:
        for task in active.values(): task.cancel()
        await asyncio.gather(*active.values(),return_exceptions=True)


async def service(pool, *, status=None):
    """Retry infrastructure failures; never replay an uncertain running turn."""
    status = status if status is not None else {}
    status['state'] = 'starting'
    delay = 0.5
    try:
        while True:
            try:
                await _service(pool, status)
            except asyncio.CancelledError:
                raise
            except Exception:
                status['state'] = 'retrying'
                log.exception('MainAgent scheduler failed; retrying persisted turns')
                await asyncio.sleep(delay)
                delay = min(5, delay * 2)
    finally:
        status['state'] = 'stopped'
