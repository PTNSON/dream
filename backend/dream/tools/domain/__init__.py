"""Domain-tool registry (pentest-domain capabilities, NOT the generic agent tools).

Generic tools (fs/shell/web) live in dream/tools/{fs,shell,web}.py and are always wired.
To add a DOMAIN capability: drop a module here exposing `tools(store, intent_id) -> list`
and append it to _MODULES. Empty by default — the worker's offensive capability is the
generic http_request + run_command, driven by the LLM.
"""
from __future__ import annotations

from typing import Optional

# Domain modules, each exposing tools(store, intent_id) -> list[BaseTool]. None yet.
_MODULES: list = []


def default_domain_tools(store=None, intent_id: Optional[int] = None) -> list:
    out: list = []
    for mod in _MODULES:
        out.extend(mod.tools(store, intent_id))
    return out
