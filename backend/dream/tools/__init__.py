"""Tool layer.

  graph.py    graph-interaction tools (planner read/dispatch + worker write-back)
  goals.py    goals-agent tools (constraints, scope, set_goals)
  reporter.py evidence reads + finding report persistence (no testing tools)
  fs.py       filesystem base tools (Read/Write/Edit/LS + Glob/Grep)
  shell.py    Bash + sleep — guard-gated
  web.py      WebFetch (+ optional web_search) + the scope-checked HTTP engine
  domain/     pluggable domain tools — add a module + register it in domain/__init__.py
"""
from __future__ import annotations

from ._harden import harden
from .custom import make_custom_tools
from .domain import default_domain_tools
from .fs import make_fs_tools
from .goals import make_goals_tools
from .graph import make_planner_tools, make_worker_graph_tools
from .reporter import make_reporter_tools
from .shell import make_shell_tools
from .skill import make_skill_tools
from .web import make_http_caller, make_web_tools


def default_tools(store, intent_id, workdir, *, full):
    """Dream's base/capability tools — the analogue of Weaver's actool.DefaultTools(): the set
    every role that needs them receives, always available (not catalog-bound). Keep the names in
    sync with agent_runtime.BASE_TOOL_NAMES (Bash, Read/Write/Edit/LS, Glob/Grep, WebFetch,
    http_request, web_search, sleep)."""
    return (make_fs_tools(workdir, full=full)
            + make_shell_tools(store, intent_id, workdir)
            + make_web_tools(store, intent_id, workdir))


__all__ = [
    "harden",
    "default_tools",
    "make_http_caller",
    "make_goals_tools",
    "make_planner_tools",
    "make_worker_graph_tools",
    "make_reporter_tools",
    "make_fs_tools",
    "make_shell_tools",
    "make_web_tools",
    "make_skill_tools",
    "make_custom_tools",
    "default_domain_tools",
]
