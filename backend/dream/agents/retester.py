"""Retester agent — re-verifies ONE finding. Runs on demand, outside the worker pool."""
from __future__ import annotations

from langgraph.prebuilt import create_react_agent

from .. import tools
from ..llm import get_model
from ..storage import Store
from ..tools.retest import make_retester_tools
from ._shared import get_checkpointer, make_pre_model_hook


def build_retester_agent(store: Store, finding_id: int, domain_tools: list, workdir: str,
                         system: str, on_conclude=None):
    tool_set = (
        make_retester_tools(store, finding_id, domain_tools, on_conclude=on_conclude)
        + tools.make_fs_tools(workdir, full=False)
        + tools.make_shell_tools(store, finding_id, workdir)
        + tools.make_web_tools(store, finding_id, workdir)
    )
    return create_react_agent(
        get_model(),
        tools.harden(tool_set),
        prompt=system,
        checkpointer=get_checkpointer(),
        pre_model_hook=make_pre_model_hook(),
    )
