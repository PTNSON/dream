"""Goals-decomposer agent. Runs ONCE at task creation. Prompt is DB-editable (seeded)."""
from __future__ import annotations

from langgraph.prebuilt import create_react_agent

from .. import tools
from ..llm import get_model
from ..storage import Store
from ..agent_runtime import configured_agent


def build_goals_agent(store: Store, system: str):
    return configured_agent(store, 'goals', system, tools.make_goals_tools(store), get_model)
