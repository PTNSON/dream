"""Local-only subprocess fixture. Never calls a provider or target."""
import asyncio
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_agent_context import ContextChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from dream import main as cli
from dream.agent_logging import invoke_agent
from dream.agents.worker import build_worker_agent
from dream.recovery import TaskOwner
from dream.storage import Store, create_pool


async def main():
    mode, task_id = sys.argv[1], int(sys.argv[2])
    if mode == 'resume':
        def planner(store, *args, **kwargs):
            async def run(*args, **kwargs):
                if not await store.has_active_intent():
                    async with store.pool.acquire() as con:
                        goal = await con.fetchval("SELECT id FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal' LIMIT 1", store.exp_id)
                        fact = await con.fetchval("SELECT id FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact' LIMIT 1", store.exp_id)
                    await store.prove_goal(goal, fact, 'local fixture observation')
                return {}
            return SimpleNamespace(ainvoke=run)
        sys.argv = ['dream', '--resume', str(task_id), '--workers', '1']
        with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=[AIMessage(content='resumed final')])), \
                patch('dream.engine.engine.agents.build_planner_agent', side_effect=planner), \
                patch('dream.main._decompose', side_effect=AssertionError('resume must not rerun Goals')):
            await cli.amain()
        return

    pool = await create_pool(os.environ['DREAM_PG_DSN'])
    try:
        store = Store(pool, task_id)
        async with TaskOwner(store) as owner:
            await owner.prepare_budget()
            intent = await store.claim_next('killed-process')
            iid = intent['id']
            async def effect_then_wait():
                """Commit a local graph fact, then wait to be forcibly terminated."""
                await store.record_fact(iid, 'effect committed once')
                print('READY', flush=True)
                await asyncio.Event().wait()
            domain = [StructuredTool.from_function(coroutine=effect_then_wait, name='effect_then_wait')]
            call = ({'name': 'effect_then_wait', 'args': {}, 'id': 'effect-call'} if mode == 'pending'
                    else {'name': 'record_fact', 'args': {'summary': 'effect committed once'}, 'id': 'fact-call'})
            with patch('dream.agents.worker.get_model', return_value=ContextChatModel(responses=[AIMessage(content='', tool_calls=[call])])):
                agent = build_worker_agent(store, iid, 'test', domain, '.', 'local fixture agent')
            async def run(inputs, **kwargs):
                return await agent.ainvoke(inputs, **kwargs, **({'interrupt_after': ['tools']} if mode == 'safe' else {}))
            await invoke_agent(SimpleNamespace(ainvoke=run), {'messages': [HumanMessage('original input')]},
                               store=store, role='worker', node_id=iid,
                               config={'configurable': {'thread_id': f'intent-{iid}'}}, durability='sync')
            print('READY', flush=True)
            await asyncio.Event().wait()
    finally:
        await pool.close()


asyncio.run(main())
