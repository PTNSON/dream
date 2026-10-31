"""Tool layer.

  graph.py    graph-interaction tools (planner read/dispatch + worker write-back)
  goals.py    goals-agent tools (constraints, scope, set_goals)
  reporter.py evidence reads + finding report persistence (no testing tools)
  fs.py       filesystem tools (read/write/edit/ls + glob/grep)
  shell.py    run_command (Bash) + sleep — guard-gated
  web.py      http_request / web_fetch (+ optional web_search)
  domain/     pluggable domain tools — add a module + register it in domain/__init__.py
"""
from __future__ import annotations

from ._harden import harden
from .domain import default_domain_tools
from .fs import make_fs_tools
from .goals import make_goals_tools
from .graph import make_planner_tools, make_worker_graph_tools
from .reporter import make_reporter_tools
from .shell import make_shell_tools
from .skill import make_skill_tools
from .web import make_web_tools

__all__ = [
    "harden",
    "make_goals_tools",
    "make_planner_tools",
    "make_worker_graph_tools",
    "make_reporter_tools",
    "make_fs_tools",
    "make_shell_tools",
    "make_web_tools",
    "make_skill_tools",
    "default_domain_tools",
]
