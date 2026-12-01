"""Exclusive task ownership, fenced Store connections and persisted run budgets."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
import logging
import os
import uuid

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from .config import CONFIG
from .message_history import complete_invalid_tool_calls

log = logging.getLogger('dream.recovery')
_current = ContextVar('dream_task_owner', default=None)


class TaskBusy(ValueError):
    pass


class RecoveryRequired(ValueError):
    pass


class TaskControlConflict(TaskBusy):
    pass


class TaskControlRequested(asyncio.CancelledError):
    pass


class OwnershipLost(asyncio.CancelledError):
    pass


def current_owner():
    return _current.get()


async def verify_owner():
    owner = current_owner()
    if owner is not None:
        await owner.verify()


def worker_resume_input(messages):
    """Resume: keep complete conversation, discard an unfinished tail.

    LangGraph may persist individual parallel tool results rather than one batch
    transcript. Treat that tail as one batch: retain it only if all calls have a
    result. Historical checkpoints/operator logs remain untouched.
    A fresh graph input starts at the model hook instead of replaying pending tools.
    """
    messages = complete_invalid_tool_calls(messages)
    while messages:
        index = len(messages) - 1
        while index >= 0 and isinstance(messages[index], ToolMessage):
            index -= 1
        if index < 0 or not isinstance(messages[index], AIMessage) or not messages[index].tool_calls:
            break
        calls = {call['id'] for call in messages[index].tool_calls}
        calls.update(call['id'] for call in messages[index].invalid_tool_calls if call.get('id'))
        results = {message.tool_call_id for message in messages[index + 1:]}
        if calls.issubset(results):
            break
        messages = messages[:index]
    return {'messages': [RemoveMessage(id=REMOVE_ALL_MESSAGES), *messages,
                         HumanMessage('Continue execution.')]}


class FencedPool:
    """Never restore a stale Store to its raw pool: late callbacks must stay fenced."""
    def __init__(self, owner):
        self.owner = owner

    @asynccontextmanager
    async def acquire(self, **kwargs):
        async with self.owner.raw_pool.acquire(**kwargs) as con:
            async with con.transaction():
                await self.owner.check_connection(con)
                yield con


class TaskOwner:
    def __init__(self, store, *, initialize=False, resume=False, auxiliary=False, admission_token=None, allow_paused=False):
        self.store = store
        self.raw_pool = store.pool.owner.raw_pool if isinstance(store.pool, FencedPool) else store.pool
        self.initialize, self.resume, self.auxiliary = initialize, resume, auxiliary
        self.admission_token = admission_token
        self.allow_paused = allow_paused
        self.token = uuid.uuid4()
        self.conn = None
        self.lost = self.released = False
        self.control_action = None
        self.candidates = []
        self._monitor = None
        self._locked = False
        self._key = f'dream-task-owner:{store.exp_id}'

    def live(self):
        return not self.lost and not self.released and self.conn is not None and not self.conn.is_closed()

    def execution_allowed(self):
        return self.live() and not self.control_action

    def request_control(self, action):
        if action and not self.control_action:
            self.control_action = action
            if not self._parent.cancelling():
                self._parent.cancel()

    def lose(self):
        if not self.lost and not self.released:
            self.lost = True
            log.error('task #%s lost its owner connection; stopping this process run', self.store.exp_id)
            if self._parent is not asyncio.current_task():
                self._parent.cancel()

    async def check_connection(self, con):
        if not self.live():
            self.lose()
            raise OwnershipLost('task owner is no longer active')
        token = await con.fetchval('SELECT owner_token FROM task_runtime WHERE exploration_id=$1 FOR SHARE', self.store.exp_id)
        if token != self.token:
            self.lose()
            raise OwnershipLost('task owner token changed')

    async def verify(self):
        async with self.raw_pool.acquire() as con:
            async with con.transaction():
                await self.check_connection(con)
                from .task_control import requested_action
                command = await con.fetchrow('SELECT state,control_action FROM task_executions WHERE exploration_id=$1', self.store.exp_id)
                action = requested_action(command)
                if action:
                    self.request_control(action)
                    raise TaskControlRequested(f'task {action} requested')

    async def __aenter__(self):
        self._parent = asyncio.current_task()
        self.conn = await self.raw_pool.acquire(timeout=5)
        try:
            locked = await self.conn.fetchval('SELECT pg_try_advisory_lock(hashtextextended($1,0))', self._key)
            if not locked:
                raise TaskBusy(f'task #{self.store.exp_id} is already owned by another process')
            self._locked = True
            async with self.conn.transaction():
                await self.conn.execute("SET LOCAL lock_timeout='5s'")
                status = await self.conn.fetchval('SELECT status FROM explorations WHERE id=$1', self.store.exp_id)
                if status is None:
                    raise ValueError('task does not exist')
                row = await self.conn.fetchrow('SELECT * FROM task_runtime WHERE exploration_id=$1 FOR UPDATE', self.store.exp_id)
                admission = await self.conn.fetchrow(
                    'SELECT state,token,control_action FROM task_executions WHERE exploration_id=$1 FOR SHARE', self.store.exp_id)
                if admission and ((admission['state'] == 'paused' and not (self.auxiliary and self.allow_paused)) or
                                  (admission['state'] == 'running' and admission['control_action'])):
                    raise TaskControlConflict('task is paused or still stopping; wait for control acknowledgement before Resume')
                if not self.auxiliary:
                    if admission and admission['state'] in ('queued', 'running'):
                        if admission['state'] != 'running' or admission['token'] != self.admission_token:
                            raise TaskBusy('task is managed by the persistent queue')
                    elif self.admission_token is not None:
                        raise TaskBusy('task admission was revoked')
                    if status != 'open':
                        raise RecoveryRequired(f'task is {status}; resume never reopens a terminal task')
                    if self.resume and (not row or row['version'] != 1 or row['phase'] != 'ready'):
                        raise RecoveryRequired('task has no ready durable run; legacy/unfinished goal initialization cannot be resumed')
                    if self.resume and row['workdir'] != os.path.abspath(CONFIG.command_workdir):
                        raise RecoveryRequired('workdir changed; resume requires the original mounted artifact directory')
                    auxiliary_only = row and row['version'] == 0 and row['phase'] == 'legacy'
                    if auxiliary_only:
                        auxiliary_only = not await self.conn.fetchval(
                            "SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND kind<>'begin')", self.store.exp_id)
                    if not self.resume and row and not (self.initialize and auxiliary_only):
                        raise RecoveryRequired('task has already started; use --resume')
                self._prior_state = row['run_state'] if row else 'idle'
                await self.conn.execute(
                    'INSERT INTO task_runtime(exploration_id,version,owner_token,heartbeat_at,phase,run_state,workdir) '
                    'VALUES($1,$2,$3,clock_timestamp(),$4,\'running\',$5) '
                    'ON CONFLICT(exploration_id) DO UPDATE SET owner_token=$3,heartbeat_at=clock_timestamp(),run_state=\'running\', '
                    'version=CASE WHEN $6 THEN $2 ELSE task_runtime.version END, '
                    'phase=CASE WHEN $6 THEN $4 ELSE task_runtime.phase END, '
                    'workdir=CASE WHEN $6 THEN $5 ELSE task_runtime.workdir END',
                    self.store.exp_id, 0 if self.auxiliary else 1, self.token,
                    'legacy' if self.auxiliary else ('initializing' if self.initialize else 'ready'),
                    os.path.abspath(CONFIG.command_workdir), self.initialize and not self.auxiliary)
                if self.resume:
                    rows = await self.conn.fetch(
                        "SELECT id FROM exploration_nodes WHERE exploration_id=$1 AND kind='intent' "
                        "AND (state='running' OR payload->>'_resume_pending'='true' OR id=ANY($2::bigint[])) ORDER BY id",
                        self.store.exp_id, row['review_ids'])
                    self.candidates = [r['id'] for r in rows]
                    await self.conn.execute(
                        "UPDATE exploration_nodes SET state='open',owner=NULL,completed_at=NULL,blocked_reason=NULL, "
                        "payload=payload || '{\"_resume_pending\":true}'::jsonb WHERE id=ANY($1::bigint[])", self.candidates)
                    # Older builds parked uncertain tools here. Resume now follows
                    # the full-conversation policy; keep the column for schema compatibility, not a UI gate.
                    await self.conn.execute('UPDATE task_runtime SET review_ids=\'{}\' WHERE exploration_id=$1', self.store.exp_id)
                    await self.conn.execute(
                        "UPDATE agent_sessions SET state='interrupted',log_complete=false,ended_at=now() "
                        "WHERE exploration_id=$1 AND state='running' AND agent<>'mainagent'", self.store.exp_id)
            self.store.pool = FencedPool(self)
            self._context_token = _current.set(self)
            self._monitor = asyncio.create_task(self._heartbeat())
            return self
        except BaseException:
            await self._unlock()
            raise

    async def mark_ready(self):
        async with self.store.pool.acquire() as con:
            await con.execute("UPDATE task_runtime SET phase='ready' WHERE exploration_id=$1", self.store.exp_id)

    async def prepare_budget(self):
        async with self.store.pool.acquire() as con:
            await con.execute(
                'UPDATE task_runtime SET deadline_at=CASE WHEN started_at IS NULL AND $2::double precision>0 '
                "THEN clock_timestamp()+$2::double precision*interval '1 second' ELSE deadline_at END, "
                'started_at=COALESCE(started_at,clock_timestamp()) WHERE exploration_id=$1',
                self.store.exp_id, float(CONFIG.deadline_seconds))
            return await con.fetchval(
                'SELECT extract(epoch FROM deadline_at-clock_timestamp())::double precision '
                'FROM task_runtime WHERE exploration_id=$1', self.store.exp_id)

    async def wrapup_remaining(self):
        async with self.store.pool.acquire() as con:
            await con.execute(
                "UPDATE task_runtime SET settle_deadline_at=COALESCE(settle_deadline_at,clock_timestamp()+$2*interval '1 second') "
                'WHERE exploration_id=$1', self.store.exp_id, float(CONFIG.settle_timeout_seconds))
            return await con.fetchval(
                'SELECT GREATEST(0,extract(epoch FROM settle_deadline_at-clock_timestamp()))::double precision '
                'FROM task_runtime WHERE exploration_id=$1', self.store.exp_id)

    async def _heartbeat(self):
        try:
            while True:
                await asyncio.sleep(1)
                async with asyncio.timeout(3):
                    token = await self.conn.fetchval('SELECT owner_token FROM task_runtime WHERE exploration_id=$1', self.store.exp_id)
                    if token != self.token:
                        raise RuntimeError('owner token changed')
                    from .task_control import requested_action
                    command = await self.conn.fetchrow('SELECT state,control_action FROM task_executions WHERE exploration_id=$1', self.store.exp_id)
                    self.request_control(requested_action(command))
                    # A healthy long Store transaction holds FOR SHARE. Do not mistake
                    # its row lock for a lost owner; timestamp refresh is best effort.
                    await self.conn.execute(
                        'UPDATE task_runtime SET heartbeat_at=clock_timestamp() WHERE exploration_id=$1 AND '
                        'exploration_id IN (SELECT exploration_id FROM task_runtime WHERE exploration_id=$1 FOR UPDATE SKIP LOCKED)',
                        self.store.exp_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception('task #%s ownership heartbeat failed', self.store.exp_id)
            self.lose()

    async def _unlock(self):
        if self.conn is not None:
            try:
                async with asyncio.timeout(3):
                    if self._locked and not self.conn.is_closed():
                        await self.conn.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))', self._key)
            except Exception:
                try:
                    self.conn.terminate()
                except Exception:
                    pass
            finally:
                await self.raw_pool.release(self.conn)
                self.conn = None

    async def _release(self, exc_type):
        self.released = True
        if self._monitor is not None:
            self._monitor.cancel()
            await asyncio.gather(self._monitor, return_exceptions=True)
        try:
            async with asyncio.timeout(3):
                async with self.raw_pool.acquire() as con:
                    state = self._prior_state if self.auxiliary else ('interrupted' if exc_type else 'idle')
                    reason = ('recovery_error' if exc_type and issubclass(exc_type, RecoveryRequired)
                              else 'interrupted' if exc_type else 'released')
                    await con.execute(
                        "UPDATE task_runtime SET owner_token=NULL,run_state=CASE WHEN NOT $4 AND "
                        "(SELECT status FROM explorations WHERE id=$1)<>'open' THEN 'terminal' ELSE $3 END, "
                        "stop_reason=CASE WHEN $4 THEN stop_reason WHEN (SELECT status FROM explorations WHERE id=$1)<>'open' "
                        "THEN 'terminal:'||(SELECT status FROM explorations WHERE id=$1) ELSE $5 END "
                        'WHERE exploration_id=$1 AND owner_token=$2',
                        self.store.exp_id, self.token, state, self.auxiliary, reason)
        except Exception:
            log.warning('could not close runtime metadata for task #%s', self.store.exp_id)
        finally:
            await self._unlock()

    async def __aexit__(self, exc_type, exc, tb):
        _current.reset(self._context_token)
        cleanup = asyncio.create_task(self._release(exc_type))
        try:
            await asyncio.wait_for(asyncio.shield(cleanup), 7)
        except asyncio.CancelledError:
            try:
                await asyncio.wait_for(asyncio.shield(cleanup), 7)
            finally:
                raise
        except asyncio.TimeoutError:
            if self.conn is not None:
                try:
                    self.conn.terminate()
                except Exception:
                    pass
            cleanup.cancel()
            await asyncio.gather(cleanup, return_exceptions=True)
