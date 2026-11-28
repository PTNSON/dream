"""Goals-agent tools: extract constraints + scope, then decompose objectives."""
from __future__ import annotations

from langchain_core.tools import StructuredTool

from ..storage import Store
from .task_inputs import GoalInput, ConstraintInput


def make_goals_tools(store: Store) -> list:
    async def set_constraints(constraints: list[ConstraintInput]) -> str:
        """constraints: a list of {type, text, reason?} where type is 'deny' or 'allow'."""
        n = 0
        for c in constraints:
            await store.add_constraint(c.type, c.text, c.reason)
            n += 1
        return f"{n} constraint(s) registered"

    async def add_task_scope(kind: str, value: str, reason: str = "") -> str:
        """kind: url|host_port|root_domain|subdomain|ip|cidr. URL keeps scheme/host/port."""
        return await store.add_task_scope(kind, value, reason)

    async def set_goals(goals: list[GoalInput]) -> str:
        """goals: a list of {text, vulnclass?}. Each is one final, verifiable outcome."""
        n = 0
        for g in goals:
            await store.add_goal(g.text, g.vulnclass)
            n += 1
        return f"{n} goal(s) registered"

    return [
        StructuredTool.from_function(coroutine=set_constraints, name="set_constraints",
            description="Register explicit operating constraints (deny/allow) before decomposing goals."),
        StructuredTool.from_function(coroutine=add_task_scope, name="add_task_scope",
            description="Register the authorized target scope stated in the objective/description; the first "
                        "rule creates or links the campaign's attack-surface target."),
        StructuredTool.from_function(coroutine=set_goals, name="set_goals",
            description="Submit the decomposed final objectives, then stop."),
    ]
