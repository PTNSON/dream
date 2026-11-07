"""Durable task control; acknowledge only after both execution locks are released."""
from __future__ import annotations

from .recovery import TaskControlConflict
from .storage.base import validate_id


def requested_action(row):
    if row and row['state'] == 'running':
        return row['control_action']
    return None


async def settle_control(con, task_id):
    """Caller holds task_executions row lock. Never acknowledge a still-live owner."""
    row = await con.fetchrow('SELECT state,control_action FROM task_executions WHERE exploration_id=$1', task_id)
    if not row or not row['control_action'] or row['state'] in ('paused', 'stopped'):
        return False
    for key in (f'dream-task-execution:{task_id}', f'dream-task-owner:{task_id}'):
        if not await con.fetchval('SELECT pg_try_advisory_xact_lock(hashtextextended($1,0))', key):
            return False
    status = await con.fetchval('SELECT status FROM explorations WHERE id=$1', task_id)
    action = row['control_action']
    state = 'stopped' if action == 'stop' else ('paused' if status == 'open' else 'completed')
    if state == 'paused':
        await con.execute(
            "UPDATE exploration_nodes SET state='open',owner=NULL,completed_at=NULL,blocked_reason=NULL, "
            "payload=payload || '{\"_resume_pending\":true}'::jsonb WHERE exploration_id=$1 AND kind='intent' "
            "AND (state='running' OR (state='stopped' AND payload->>'_resume_pending'='true'))", task_id)
    elif state == 'stopped':
        await con.execute(
            "UPDATE exploration_nodes SET state='stopped',owner=NULL,completed_at=COALESCE(completed_at,now()), "
            "blocked_reason='task stopped by user' WHERE exploration_id=$1 AND kind='intent' AND state IN ('open','running','paused')", task_id)
    await con.execute(
        "UPDATE agent_sessions SET state='interrupted',log_complete=false,ended_at=now() WHERE exploration_id=$1 AND state='running' AND agent<>'mainagent'", task_id)
    await con.execute(
        "UPDATE registry_conversations SET state='interrupted',updated_at=now() WHERE exploration_id=$1 AND state='running'", task_id)
    await con.execute(
        "UPDATE registry_jobs j SET state='interrupted',error='Task controlled by user',finished_at=now() FROM registry_events e "
        "WHERE e.id=j.event_id AND e.exploration_id=$1 AND j.state='running'", task_id)
    await con.execute(
        'UPDATE task_runtime SET owner_token=NULL,run_state=$2,stop_reason=$3 WHERE exploration_id=$1', task_id, state, f'user:{action}')
    await con.execute(
        'UPDATE task_executions SET state=$2,control_ack_at=clock_timestamp(),ended_at=clock_timestamp(),error=NULL WHERE exploration_id=$1', task_id, state)
    return True


async def request_control(pool, task_id, action, reason=''):
    validate_id(task_id, 'task_id')
    if action not in ('pause', 'stop'):
        raise ValueError('action must be pause or stop')
    if not isinstance(reason, str) or len(reason) > 4000 or '\x00' in reason:
        raise ValueError('reason must contain at most 4000 characters without NUL')
    async with pool.acquire() as con, con.transaction():
        task = await con.fetchrow('SELECT status,conversation_only FROM explorations WHERE id=$1 FOR UPDATE', task_id)
        if not task or task['conversation_only']:
            raise ValueError('task not found')
        old = await con.fetchrow('SELECT * FROM task_executions WHERE exploration_id=$1 FOR UPDATE', task_id)
        if task['status'] != 'open':
            if action == 'stop' and task['status'] == 'stopped':
                await settle_control(con, task_id)
                return
            raise TaskControlConflict('terminal tasks cannot be paused or controlled again')
        if old and old['state'] == 'paused' and action == 'pause':
            return
        if old and old['control_action'] == action and old['state'] == 'running':
            await settle_control(con, task_id)
            return
        runtime = await con.fetchrow('SELECT version,phase FROM task_runtime WHERE exploration_id=$1', task_id)
        # A direct CLI run may not have an admission row. Ownership remains the
        # authority; the heartbeat/tool boundary also observes this command.
        from .config import CONFIG
        await con.execute(
            "INSERT INTO task_executions(exploration_id,state,mode,workers,control_action,control_reason,control_requested_at) "
            "VALUES($1,'running',$2,$3,$4,$5,clock_timestamp()) ON CONFLICT(exploration_id) DO UPDATE "
            "SET state='running',control_action=$4,control_reason=$5,control_requested_at=clock_timestamp(),control_ack_at=NULL",
            task_id, 'resume' if runtime and runtime['phase'] == 'ready' else 'bootstrap', CONFIG.workers, action, reason)
        if action == 'stop':
            await con.execute("UPDATE explorations SET status='stopped',updated_at=now() WHERE id=$1 AND status='open'", task_id)
            await con.execute("UPDATE operation_jobs SET cancel_requested=true,state=CASE WHEN state='queued' THEN 'cancelled' ELSE state END,finished_at=CASE WHEN state='queued' THEN now() ELSE finished_at END WHERE exploration_id=$1 AND state IN ('queued','running')",task_id)
        await settle_control(con, task_id)
