"""Real Engine owner/directive loop in a separate process; no model or target."""
import asyncio
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import asyncpg
from dream.storage import Store
from dream.storage.db import _init_connection
from dream.recovery import TaskOwner
from dream.engine.engine import Engine
from dream.agents._shared import make_pre_model_hook


async def main():
    pool=await asyncpg.create_pool(os.environ['DREAM_PG_DSN'],init=_init_connection,min_size=2,max_size=6)
    tid=int(sys.argv[1]);ready=Path(sys.argv[2])
    try:
        store=Store(pool,tid)
        async with TaskOwner(store,initialize=True) as owner:
            await owner.mark_ready()
            iid=await store.add_intent('local running worker')
            await store.cas_intent_state(iid,'open','running')
            engine=Engine(store,'fixture',lambda *_:[])
            async def work():
                hook=make_pre_model_hook(store=store,intent_id=iid)
                while True:
                    updates=await hook({'messages':[]})
                    if updates.get('messages'):
                        await store.record_fact(iid,'correction received in child',detail=updates['messages'][0].content)
                        return
                    await asyncio.sleep(0.05)
            worker=asyncio.create_task(work());engine._work[iid]=worker
            listener=asyncio.create_task(engine._operator_loop())
            ready.write_text(json.dumps({'intent_id':iid,'pid':os.getpid()}),encoding='utf8')
            try:await asyncio.wait_for(worker,20)
            finally:
                listener.cancel();worker.cancel()
                await asyncio.gather(listener,worker,return_exceptions=True)
    finally:await pool.close()


if __name__=='__main__':asyncio.run(main())
