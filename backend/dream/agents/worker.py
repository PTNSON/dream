"""Worker agent — claims ONE intent, writes facts back, stops. Built per intent.

The intent mandate is pinned into the SYSTEM PROMPT (system_prompt, built by the engine),
so compaction can never trim away what the worker is supposed to do: the worker system prompt
is rebuilt each run and never compacted. Only the degradable global overview rides in the user
message.

Toolset: graph write-back + the "hands"
(read/write/edit/ls + run_command/sleep + http_request/web_fetch) + domain tools.
"""
from __future__ import annotations

from typing import Callable, Optional

from langgraph.prebuilt import create_react_agent

from .. import tools
from ..llm import get_model
from ..storage import Store
from ._shared import get_checkpointer, make_pre_model_hook
from ..agent_runtime import configured_agent


def build_worker_agent(
    store: Store,
    intent_id: int,
    worker: str,
    domain_tools: list,
    workdir: str,
    system_prompt: str,
    skill_names: Optional[list[str]] = None,
    on_finding: Optional[Callable[[str], None]] = None,
    drain_steer: Optional[Callable[[], Optional[str]]] = None,
    on_finding_recorded: Optional[Callable[[int, str], None]] = None,
):
    tool_set = (
        tools.make_worker_graph_tools(store, intent_id, worker, on_finding=on_finding,
                                      on_finding_recorded=on_finding_recorded, workdir=workdir)
        + tools.make_fs_tools(workdir, full=False)
        + tools.make_shell_tools(store, intent_id, workdir)
        + tools.make_web_tools(store, intent_id, workdir)
        + tools.make_skill_tools(store, "worker", skill_names or [])
        + domain_tools
    )
    return configured_agent(store, 'worker', system_prompt, tool_set, get_model,
        browser_context={'intent_id': intent_id, 'workdir': workdir}, workdir=workdir,
        checkpointer=get_checkpointer(store),
        pre_model_hook=make_pre_model_hook(drain_steer,
            store=store if issubclass(type(store), Store) else None, intent_id=intent_id),
    )
