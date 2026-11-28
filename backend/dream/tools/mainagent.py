"""MainAgent observes and sends durable operator directives; no target-execution tools."""
from langchain_core.tools import StructuredTool
from pydantic import StrictInt
from .graph import make_planner_tools
from .task_inputs import GoalInput, ConstraintInput
from ..task_directives import TaskDirectives


def make_mainagent_tools(store):
    read = [t for t in make_planner_tools(store) if t.name not in ('add_intent','prove_goal','todo_write')]
    directives = TaskDirectives(store.pool, store.exp_id)

    async def add_hint(message: str) -> dict:
        """Save strategic direction and wake this task's planner."""
        return await directives.hint(message)

    async def add_intent(summary: str, parent_ids: list[StrictInt] | None = None, priority: StrictInt = 9,
                         exposure_id: StrictInt | None = None) -> dict:
        """Queue one local high-priority check, optionally on one attack-surface exposure (exposure_id).
        Source fact/finding parent IDs are read-only references."""
        return await directives.intent(summary, parent_ids, priority, exposure_id)

    async def set_goals(goals: list[GoalInput]) -> dict:
        """Add explicitly requested final objectives: [{text,vulnclass?}]. Resumes completed/paused tasks."""
        return await directives.goals([goal.model_dump() for goal in goals])

    async def set_constraints(constraints: list[ConstraintInput]) -> dict:
        """Add operator allow/deny instructions: [{type,text,reason?}]. Does not broaden target scope."""
        return await directives.constraints([constraint.model_dump() for constraint in constraints])

    async def steer_work(intent_id: StrictInt, message: str) -> dict:
        """Queue a correction to a running local worker's next action. Inspect its output first."""
        return await directives.worker(intent_id, message)

    async def kill_work(intent_id: StrictInt, reason: str) -> dict:
        """Request cancellation of a running local worker, preserving committed observations."""
        return await directives.worker(intent_id, reason, kill=True)

    return read + [StructuredTool.from_function(coroutine=fn) for fn in
                   (add_hint, add_intent, set_goals, set_constraints, steer_work, kill_work)]
