"""Shared agent infrastructure: checkpointer provider + a compaction/steer pre-model hook."""
from __future__ import annotations

from typing import Callable, Optional

from langchain_core.messages import HumanMessage
from langchain_core.messages.utils import count_tokens_approximately, trim_messages
from langgraph.checkpoint.memory import MemorySaver

from ..config import CONFIG

# Checkpointer = per-intent transcript store for resume WITHIN a run (process-local).
# Cross-restart resume (a Postgres checkpointer) is intentionally not wired — not needed
# for a single-shot CLI run.
_checkpointer = MemorySaver()


def get_checkpointer():
    return _checkpointer


_STEER_PREFIX = (
    "[Live planner correction] {msg}\n"
    "(This is the planner's immediate instruction for this intent; it takes precedence over "
    "your current plan. Adjust your next action accordingly.)"
)


def make_pre_model_hook(drain_steer: Optional[Callable[[], Optional[str]]] = None):
    """A pre-model hook that (1) injects queued planner steering and (2) compacts history.

    Returns a hook usable as create_react_agent(pre_model_hook=...). Compaction trims the
    sent-to-model messages to CONFIG.compaction_tokens without mutating stored state
    (via `llm_input_messages`), so long tool-heavy runs stay inside the context window.
    """
    async def pre_model_hook(state):
        messages = list(state["messages"])
        updates: dict = {}
        if drain_steer is not None:
            msg = drain_steer()
            if msg:
                steer = HumanMessage(_STEER_PREFIX.format(msg=msg))
                messages.append(steer)
                updates["messages"] = [steer]  # persist the correction into state
        trimmed = trim_messages(
            messages,
            max_tokens=CONFIG.compaction_tokens,
            token_counter=count_tokens_approximately,
            strategy="last",
            include_system=True,
            start_on="human",
            allow_partial=False,
        )
        updates["llm_input_messages"] = trimmed  # what the model sees this step
        return updates

    return pre_model_hook
