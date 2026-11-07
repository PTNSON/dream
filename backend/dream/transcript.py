"""Versioned operator-history JSONL exports. PostgreSQL remains authoritative.

Use an independent operator pool (CLI/API), not a task-owned FencedPool. A bounded
cursor prefetch streams a coherent read-only snapshot without blocking writers.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import uuid

from .storage.base import validate_id


_WHERE = ('s.exploration_id=$1 AND ($2::bigint IS NULL OR s.node_id=$2) '
          'AND ($3::bigint IS NULL OR s.id=$3) AND ($4::text IS NULL OR s.phase=$4)')
_CONVERSATION = (
    "LEFT JOIN registry_conversations c ON c.exploration_id=s.exploration_id AND c.id="
    "CASE WHEN s.agent='custom' AND s.phase ~ "
    "'^conversation:[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$' "
    "THEN substring(s.phase FROM 14)::uuid ELSE NULL END ")
_AGENT_KEY = "CASE WHEN s.agent='custom' THEN c.agent_key ELSE s.agent END AS agent_key"


def json_line(record: dict) -> str:
    """One physical line, UTF-8, with all source strings preserved on decoding."""
    def encode(value):
        if isinstance(value, (datetime, uuid.UUID)):
            return value.isoformat() if isinstance(value, datetime) else str(value)
        raise TypeError(f'unsupported transcript value: {type(value).__name__}')
    return (json.dumps(record, ensure_ascii=False, separators=(',', ':'), default=encode,
                       allow_nan=False).replace('\u2028', '\\u2028').replace('\u2029', '\\u2029') + '\n')


async def transcript_lines(pool, task_id: int, *, intent_id: int | None = None,
                           session_id: int | None = None, conversation_id: uuid.UUID | None = None,
                           after_id: int = 0, batch_size: int = 100):
    """Export ALL selected sessions/events, including >100 sessions and events.

    Export completeness is indicated by the final export_end record. It does not
    certify that the source log was complete or that a tool action succeeded.
    """
    validate_id(task_id, 'task_id')
    for key, value in (('intent_id', intent_id), ('session_id', session_id)):
        if value is not None:
            validate_id(value, key)
    if type(after_id) is not int or not 0 <= after_id <= 9223372036854775807:
        raise ValueError('after_id must be a nonnegative bigint')
    if type(batch_size) is not int or not 1 <= batch_size <= 100:
        raise ValueError('batch_size must be 1..100')
    if conversation_id is not None and not isinstance(conversation_id, uuid.UUID):
        raise ValueError('conversation_id must be a UUID')
    phase = f'conversation:{conversation_id}' if conversation_id else None
    args = (task_id, intent_id, session_id, phase)
    async with pool.acquire() as con:
        if con.is_in_transaction():
            raise ValueError('transcript export requires an independent operator pool')
        async with con.transaction(isolation='repeatable_read', readonly=True):
            task = await con.fetchrow('SELECT id,status,created_at FROM explorations WHERE id=$1', task_id)
            if not task:
                raise ValueError('task not found')
            if intent_id is not None and not await con.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind='intent')", intent_id, task_id):
                raise ValueError('intent not found in this task')
            if session_id is not None and not await con.fetchval(
                    'SELECT EXISTS(SELECT 1 FROM agent_sessions s WHERE ' + _WHERE + ')', *args):
                raise ValueError('session not found in this task/filter')
            if conversation_id is not None and not await con.fetchval(
                    'SELECT EXISTS(SELECT 1 FROM registry_conversations WHERE id=$1 AND exploration_id=$2)', conversation_id, task_id):
                raise ValueError('conversation not found in this task')
            through = await con.fetchval(
                'SELECT COALESCE(max(e.id),0) FROM agent_events e JOIN agent_sessions s ON s.id=e.session_id WHERE ' + _WHERE, *args)
            yield json_line({'record_type':'export', 'schema':'dream.agent-history', 'schema_version':1,
                'source':'postgresql', 'task_id':task_id, 'task_state':task['status'],
                'exported_at':datetime.now(timezone.utc), 'after_event_id':after_id, 'through_event_id':through,
                'filters':{'intent_id':intent_id,'session_id':session_id,'conversation_id':conversation_id}})
            sessions, incomplete, running = 0, 0, 0
            async for row in con.cursor(
                    'SELECT s.id,s.agent,s.node_id,s.phase,s.state,s.log_complete,s.created_at,s.ended_at,' + _AGENT_KEY +
                    ' FROM agent_sessions s ' + _CONVERSATION + 'WHERE ' + _WHERE + ' ORDER BY s.id',
                    *args, prefetch=batch_size):
                sessions += 1
                incomplete += not row['log_complete']
                running += row['state'] == 'running'
                yield json_line({'record_type':'session','task_id':task_id, **dict(row)})
            counts, last = Counter(), after_id
            async for row in con.cursor(
                    'SELECT e.id,e.session_id,e.kind,e.run_id,e.parent_run_id,e.name,e.data,e.created_at,'
                    's.agent,s.node_id,s.phase,' + _AGENT_KEY +
                    ",CASE WHEN e.kind IN ('tool_start','tool_end','tool_error') THEN COALESCE(e.name,st.name) END AS tool_name "
                    'FROM agent_events e JOIN agent_sessions s ON s.id=e.session_id ' + _CONVERSATION +
                    "LEFT JOIN agent_events st ON st.session_id=e.session_id AND st.run_id=e.run_id "
                    "AND st.kind='tool_start' AND e.kind IN ('tool_end','tool_error') "
                    'WHERE ' + _WHERE + ' AND e.id>$5 AND e.id<=$6 ORDER BY e.id',
                    *args, after_id, through, prefetch=batch_size):
                counts[row['kind']] += 1
                last = row['id']
                yield json_line({'record_type':'event','task_id':task_id, **dict(row)})
            yield json_line({'record_type':'export_end','task_id':task_id,'export_complete':True,
                'session_records':sessions,'event_records':sum(counts.values()),'event_counts':dict(counts),
                'last_event_id':last,'through_event_id':through,'incomplete_sessions':incomplete,'running_sessions':running})


async def write_transcript(pool, task_id: int, destination, **filters):
    """Atomic UTF-8 file replacement; errors/cancellation leave an old file intact."""
    path = Path(destination)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', delete=False,
                prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent) as output:
            temp = Path(output.name)
            async for line in transcript_lines(pool, task_id, **filters):
                output.write(line)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
