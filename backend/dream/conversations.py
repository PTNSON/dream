"""Run custom agents with persisted conversations, task ownership and real registry tools."""
from __future__ import annotations

import asyncio
import os
import uuid
from time import monotonic

from langchain_core.messages import HumanMessage

from .agent_runtime import RuntimeAgent, candidate_tools
from .agents._shared import get_checkpointer, make_pre_model_hook
from .agent_logging import invoke_agent
from .config import CONFIG
from .execution import RunControl, execution_scope
from .llm import get_model
from .recovery import TaskOwner, current_owner, worker_resume_input
from .registry import Registry
from .storage import Store


async def create_conversation(pool, agent_key, title, task_id=None, profile_key=None):
    cfg = await Registry(pool).get(agent_key)
    if cfg['role'] != 'custom' or not cfg['enabled']:
        raise ValueError('select an enabled custom agent; builtin roles run through their task workflows')
    cid = uuid.uuid4()
    async with pool.acquire() as con:
        async with con.transaction():
            if task_id is None:
                task_id = await con.fetchval(
                    "INSERT INTO explorations(goal,description,conversation_only) VALUES($1,'Custom agent workspace',true) RETURNING id", title)
            elif not await con.fetchval('SELECT EXISTS(SELECT 1 FROM explorations WHERE id=$1)', task_id):
                raise ValueError('task not found')
            if profile_key and not await con.fetchval('SELECT EXISTS(SELECT 1 FROM registry_profiles WHERE key=$1 AND enabled)', profile_key):
                raise ValueError('enabled model profile not found')
            row = await con.fetchrow('INSERT INTO registry_conversations(id,agent_key,exploration_id,profile_key,title) VALUES($1,$2,$3,$4,$5) RETURNING *',
                cid,agent_key,task_id,profile_key,title)
    return dict(row)


async def run_conversation(pool, cid, message, *, owned_store=None, finding_id=None):
    async with pool.acquire() as con:
        row = await con.fetchrow('SELECT * FROM registry_conversations WHERE id=$1', cid)
    if not row:
        raise ValueError('conversation not found')
    if owned_store is None:
        store = Store(pool, row['exploration_id'])
        async with TaskOwner(store, auxiliary=True):
            # A new owner proves any former conversation process no longer owns this task.
            async with store.pool.acquire() as con:
                await con.execute("UPDATE registry_conversations SET state='interrupted' WHERE exploration_id=$1 AND state='running'", store.exp_id)
            return await run_conversation(store.pool, cid, message, owned_store=store, finding_id=finding_id)
    store = owned_store
    if store.exp_id != row['exploration_id'] or current_owner() is None:
        raise ValueError('conversation requires its owned task Store')
    cfg = await Registry(store.pool).get(row['agent_key'])
    if not cfg['enabled'] or cfg['role'] != 'custom':
        raise ValueError('custom agent is disabled')
    profile = None
    if row['profile_key']:
        async with store.pool.acquire() as con:
            p = await con.fetchrow('SELECT * FROM registry_profiles WHERE key=$1', row['profile_key'])
            profile = dict(p) if p else None
    workdir = os.path.join(CONFIG.command_workdir, f'exp{store.exp_id}', 'conversations', str(cid))
    constraint = await store.constraint_block()
    agent = RuntimeAgent(store, row['agent_key'], constraint, candidate_tools(store, 'custom', workdir, finding_id),
        get_model, {'checkpointer': get_checkpointer(store), 'pre_model_hook': make_pre_model_hook()}, profile_override=profile)
    config = {'configurable': {'thread_id': f'conversation-{cid}'}, 'recursion_limit': cfg['max_turns']}
    state = await agent.aget_state(config)
    if state.values.get('messages'):
        inputs = worker_resume_input(state.values['messages'])
        inputs['messages'][-1] = HumanMessage(message)  # replace synthetic Continue with the actual new instruction
    else:
        inputs = {'messages': [HumanMessage(message)]}
    async with store.pool.acquire() as con:
        ok = await con.fetchval("UPDATE registry_conversations SET state='running',updated_at=now() WHERE id=$1 AND state<>'running' RETURNING id", cid)
    if not ok:
        raise ValueError('conversation is already running')
    final = 'error'
    control = RunControl(deadline=monotonic()+cfg['run_seconds'] if cfg['run_seconds'] else None, owner_guard=current_owner().live)
    try:
        with execution_scope(control):
            result = await invoke_agent(agent, inputs, store=store, role='custom', phase=f'conversation:{cid}',
                                        config=config, durability='sync')
        final = 'completed'
        last = result.get('messages', [])[-1] if result.get('messages') else None
        return {'conversation_id': cid, 'state': final, 'message': last.content if last else ''}
    except (asyncio.CancelledError, TimeoutError):
        final = 'interrupted'
        raise
    finally:
        control.stopped = True
        async with asyncio.timeout(5):
            async with store.pool.acquire() as con:
                await con.execute('UPDATE registry_conversations SET state=$2,updated_at=now() WHERE id=$1', cid, final)
