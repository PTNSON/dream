"""Stop at either side of a worker hook checkpoint; parent kills this process."""
import asyncio
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import asyncpg
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage

from dream.agents.worker import build_worker_agent
from dream.engine.engine import Engine
from dream.recovery import TaskOwner
from dream.storage import Store
from dream.storage.db import _init_connection
from dream.task_directives import TaskDirectives, deliver


class BlockingModel(BaseChatModel):
    ready_file: str

    @property
    def _llm_type(self):
        return 'local-blocking-checkpoint-fixture'

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, *args, **kwargs):
        raise AssertionError('fixture requires async model invocation')

    async def _agenerate(self, messages, **kwargs):
        Path(self.ready_file).write_text(json.dumps({'model_messages':[m.content for m in messages]}), encoding='utf8')
        await asyncio.Event().wait()


async def main():
    tid, iid, boundary, ready = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
    pool = await asyncpg.create_pool(os.environ['DREAM_PG_DSN'], init=_init_connection, min_size=2, max_size=8)
    try:
        store = Store(pool, tid)
        async with TaskOwner(store, initialize=True) as owner:
            await owner.mark_ready()
            await store.cas_intent_state(iid, 'open', 'running')
            engine = Engine(store, 'local recovery fixture', lambda *_: [])
            engine._work[iid] = asyncio.current_task()
            await TaskDirectives(pool, tid).hint('persistent operator focus')
            await TaskDirectives(pool, tid).worker(iid, 'durable worker correction')
            await deliver(engine)
            if boundary=='before_hook':
                ready.write_text('{}', encoding='utf8')
                await asyncio.Event().wait()
            else:
                with patch('dream.agents.worker.get_model', return_value=BlockingModel(ready_file=str(ready))):
                    worker = build_worker_agent(store, iid, 'fixture', [], '.', 'local worker')
                    await worker.ainvoke({'messages':[HumanMessage('local fixture')]},
                        config={'configurable':{'thread_id':f'intent-{iid}'}}, durability='sync')
    finally:
        await pool.close()


if __name__=='__main__':
    asyncio.run(main())
