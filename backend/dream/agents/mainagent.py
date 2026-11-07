"""MainAgent runs beside the Engine; its tools use persisted task directives."""
from ..agent_runtime import configured_agent
from ..agents._shared import get_checkpointer, make_pre_model_hook
from ..prompts.mainagent import MAINAGENT_SYSTEM
from ..tools.mainagent import make_mainagent_tools
from ..llm import get_model


async def build_mainagent(store):
    async with store.pool.acquire() as con:
        goal = await con.fetchval('SELECT goal FROM explorations WHERE id=$1',store.exp_id)
    system = MAINAGENT_SYSTEM + '\nCurrent task objective: ' + (goal or '') + '\n' + await store.constraint_block()
    return configured_agent(store,'mainagent',system,make_mainagent_tools(store),get_model,
                            checkpointer=get_checkpointer(store),pre_model_hook=make_pre_model_hook())
