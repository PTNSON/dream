"""System prompts, one module per agent."""
from __future__ import annotations

from .goals import GOALS_SYSTEM
from .planner import PLANNER_SYSTEM
from .reporter import REPORTER_SYSTEM
from .retester import RETESTER_SYSTEM
from .worker import SETTLE_WRAPUP, WORKER_SYSTEM
from .mainagent import MAINAGENT_SYSTEM

__all__ = ["GOALS_SYSTEM", "PLANNER_SYSTEM", "WORKER_SYSTEM", "RETESTER_SYSTEM", "REPORTER_SYSTEM", "SETTLE_WRAPUP"]
