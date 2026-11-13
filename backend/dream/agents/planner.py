"""Planner agent — the sole intent generator. A fresh session runs each wake.

The system prompt is passed in (fetched from the DB by the engine and {goal}-formatted),
so it can be edited at runtime — the code constant is only the seeded default.
"""
from __future__ import annotations

from typing import Callable, Optional

from langgraph.prebuilt import create_react_agent

from .. import tools
from ..llm import get_model
from ..storage import Store
from ._shared import make_pre_model_hook
from ..agent_runtime import configured_agent


def build_planner_agent(
    store: Store,
    system: str,
    workdir: str,
    skill_names: Optional[list[str]] = None,
    kill_work: Optional[Callable[[int, str], str]] = None,
    steer_work: Optional[Callable[[int, str], str]] = None,
):
    tool_set = (
        tools.make_planner_tools(store, kill_work=kill_work, steer_work=steer_work)
        + tools.make_fs_tools(workdir, full=True)
        + tools.make_shell_tools(store, None, workdir)
        + tools.make_web_tools(store, None, workdir)
        + tools.make_skill_tools(store, "planner", skill_names or [])
    )
    return configured_agent(store, 'planner', system, tool_set, get_model, workdir=workdir,
                            pre_model_hook=make_pre_model_hook())
