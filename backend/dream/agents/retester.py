"""Retester agent — re-verifies ONE finding. Runs on demand, outside the worker pool."""
from __future__ import annotations

from langgraph.prebuilt import create_react_agent

from .. import tools
from ..llm import get_model
from ..storage import Store
from ..tools.retest import make_retester_tools
from ._shared import get_checkpointer, make_pre_model_hook
from ..agent_runtime import configured_agent


def build_retester_agent(store: Store, finding_id: int, domain_tools: list, workdir: str,
                         system: str, on_conclude=None):
    tool_set = (
        make_retester_tools(store, finding_id, domain_tools, on_conclude=on_conclude)
        + tools.default_tools(store, finding_id, workdir, full=False, role="retester")
    )
    return configured_agent(store, 'retester', system, tool_set, get_model, workdir=workdir,
        checkpointer=get_checkpointer(store),
        pre_model_hook=make_pre_model_hook(),
    )
