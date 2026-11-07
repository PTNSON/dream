"""Task-bound operator history. Never exposed by the agents' trace tools."""
from __future__ import annotations

from .base import scrub, validate_id

AGENTS = ('goals', 'planner', 'worker', 'reporter', 'retester', 'custom', 'mainagent')


class AgentLogMixin:
    async def start_agent_session(self, agent: str, node_id: int | None = None,
                                  phase: str = 'run') -> int:
        if agent not in AGENTS:
            raise ValueError('unknown agent')
        if node_id is not None:
            validate_id(node_id, 'node_id')
        expected = {'worker': 'intent', 'reporter': 'finding', 'retester': 'finding'}.get(agent)
        if (expected is None) != (node_id is None):
            raise ValueError('worker/reporter/retester require their assigned node; goals/planner have no node')
        async with self.pool.acquire() as con:
            async with con.transaction():
                if expected and not await con.fetchval(
                    'SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind=$3)',
                        node_id, self.exp_id, expected):
                    raise ValueError('assigned node is not the correct kind in this task')
                from ..operation_jobs import active_operation
                operation_id=active_operation.get()
                if operation_id is not None and not await con.fetchval("SELECT EXISTS(SELECT 1 FROM operation_jobs WHERE id=$1 AND exploration_id=$2 AND state='running')",operation_id,self.exp_id):
                    raise ValueError('operation session does not belong to the active task job')
                session_id = await con.fetchval(
                    'INSERT INTO agent_sessions(exploration_id,agent,node_id,phase,operation_job_id) VALUES($1,$2,$3,$4,$5) RETURNING id',
                    self.exp_id, agent, node_id, scrub(phase),operation_id)
                if agent == 'mainagent':
                    from ..task_chat import active_turn
                    turn_id = active_turn.get()
                    if turn_id is not None:
                        await con.execute("UPDATE task_chat_turns SET session_id=$2 WHERE id=$1 AND exploration_id=$3 AND state='running'",turn_id,session_id,self.exp_id)
                return session_id

    async def _lock_agent_session(self, con, session_id: int):
        validate_id(session_id, 'session_id')
        # Serialize writes per TASK before allocating event IDs. A replay cursor cannot
        # skip a smaller ID that commits after another session's larger event ID.
        await con.fetchval('SELECT id FROM explorations WHERE id=$1 FOR UPDATE', self.exp_id)
        row = await con.fetchrow(
            'SELECT state FROM agent_sessions WHERE id=$1 AND exploration_id=$2 FOR UPDATE', session_id, self.exp_id)
        if not row or row['state'] != 'running':
            raise ValueError('session must be running in this task')

    async def append_agent_event(self, session_id: int, kind: str, run_id: str,
                                 parent_run_id: str | None, name: str | None, data: dict) -> int | None:
        async with self.pool.acquire() as con:
            async with con.transaction():
                await self._lock_agent_session(con, session_id)
                return await con.fetchval(
                    'INSERT INTO agent_events(session_id,kind,run_id,parent_run_id,name,data) '
                    'VALUES($1,$2,$3,$4,$5,$6) ON CONFLICT(session_id,kind,run_id) DO NOTHING RETURNING id',
                    session_id, kind, scrub(run_id), scrub(parent_run_id), scrub(name), scrub(data))

    async def finish_agent_session(self, session_id: int, state: str, log_complete: bool,
                                   data: dict) -> None:
        if state not in ('completed', 'interrupted', 'error'):
            raise ValueError('invalid terminal session state')
        async with self.pool.acquire() as con:
            async with con.transaction():
                await self._lock_agent_session(con, session_id)
                await con.execute(
                    "INSERT INTO agent_events(session_id,kind,run_id,data) VALUES($1,'session_end','session',$2)",
                    session_id, scrub(data))
                await con.execute(
                    'UPDATE agent_sessions SET state=$2,log_complete=$3,ended_at=now() WHERE id=$1',
                    session_id, state, log_complete)

    async def read_agent_events(self, *, intent_id: int | None = None, after_id: int = 0,
                                limit: int = 100) -> dict:
        if type(after_id) is not int or not 0 <= after_id <= 9223372036854775807:
            raise ValueError('after_id must be a nonnegative bigint')
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('limit must be between 1 and 100')
        async with self.pool.acquire() as con:
            if intent_id is not None:
                await self._trace_intent(con, intent_id)
            rows = await con.fetch(
                'SELECT e.id,e.session_id,e.kind,e.run_id,e.parent_run_id,e.name,e.data,e.created_at, '
                's.agent,s.node_id,s.phase,s.state AS session_state,s.log_complete '
                'FROM agent_events e JOIN agent_sessions s ON s.id=e.session_id '
                'WHERE s.exploration_id=$1 AND ($2::bigint IS NULL OR s.node_id=$2) AND e.id>$3 '
                'ORDER BY e.id LIMIT $4', self.exp_id, intent_id, after_id, limit + 1)
            sessions = await con.fetch(
                'SELECT id,agent,node_id,phase,state,log_complete,created_at,ended_at FROM agent_sessions '
                'WHERE exploration_id=$1 AND ($2::bigint IS NULL OR node_id=$2) ORDER BY id DESC LIMIT 101',
                self.exp_id, intent_id)
        events = [dict(r) for r in rows[:limit]]
        return {'task_id': self.exp_id, 'sessions': [dict(r) for r in sessions[:100]],
                'session_summaries_truncated': len(sessions) > 100, 'events': events,
                'has_more': len(rows) > limit,
                'next_after_id': events[-1]['id'] if events else after_id}
