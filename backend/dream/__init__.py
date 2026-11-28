"""Dream — a LangGraph two-graph agent skeleton.

Package layout (one concern per file):
  storage/   Postgres state: exploitation graph + attack surface (ASM) + constraints.
  tools/     graph-interaction tools + pluggable domain tools — what agents call.
  prompts/   planner/worker/goals system prompts, one module each.
  agents/    planner / worker / goals as LangGraph create_react_agent builders.
  engine/    asyncio orchestrator: planner loop + N worker pool + atomic claim.
  main.py    CLI entry: create a task, decompose goals, run the engine.
"""

__version__ = "0.2.0"
