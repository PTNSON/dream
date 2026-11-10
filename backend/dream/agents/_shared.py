"""Shared agent infrastructure: checkpointer provider + a compaction/steer pre-model hook."""
from __future__ import annotations

from typing import Callable, Optional

from langchain_core.messages import HumanMessage
from langchain_core.messages.utils import trim_messages
from langgraph.checkpoint.memory import MemorySaver

from ..config import CONFIG

# Memory is only the standalone/test fallback without a Store pool.
_checkpointer = MemorySaver()


def get_checkpointer(store=None):
    if store is None or getattr(store, 'pool', None) is None:
        return _checkpointer
    from ..checkpoints import PostgresCheckpointSaver
    return PostgresCheckpointSaver(store)


_STEER_PREFIX = (
    "[Live planner correction] {msg}\n"
    "(This is the planner's immediate instruction for this intent; it takes precedence over "
    "your current plan. Adjust your next action accordingly.)"
)

# Tool output (JSON, HTML, minified JS) tokenizes at roughly 2-2.5 chars/token, half the
# 4 chars/token of prose that count_tokens_approximately assumes; measured worker runs
# trimmed to the 30K budget were sent as ~60K real input tokens.
_CHARS_PER_TOKEN = 2.5


def _count_tokens(messages) -> int:
    total = 0
    for msg in messages:
        content = getattr(msg, "content", msg)
        if isinstance(content, str):
            total += len(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, str):
                    total += len(part)
                elif isinstance(part, dict):
                    total += len(str(part.get("text") or part.get("content") or ""))
    return int(total / _CHARS_PER_TOKEN)


def make_pre_model_hook(drain_steer: Optional[Callable[[], Optional[str]]] = None,
                        *, store=None, intent_id=None):
    """A pre-model hook that (1) injects queued planner steering and (2) compacts history.

    Returns a hook usable as create_react_agent(pre_model_hook=...). Compaction trims the
    sent-to-model messages to CONFIG.compaction_tokens without mutating stored state
    (via `llm_input_messages`), so long tool-heavy runs stay inside the context window.
    Workers with a Store also pull operator commands from DB; stable message IDs let
    restored synchronous checkpoints deduplicate corrections.
    """
    async def pre_model_hook(state):
        messages = list(state["messages"])
        updates: dict = {}
        if store is not None:
            from ..task_directives import worker_corrections
            corrections = await worker_corrections(store, intent_id, messages)
            if corrections:
                messages.extend(corrections)
                updates['messages'] = corrections
        if drain_steer is not None:
            msg = drain_steer()
            if msg:
                steer = HumanMessage(_STEER_PREFIX.format(msg=msg))
                messages.append(steer)
                updates.setdefault('messages', []).append(steer)  # persist into state
        trimmed = trim_messages(
            messages,
            max_tokens=CONFIG.compaction_tokens,
            token_counter=_count_tokens,
            strategy="last",
            include_system=True,
            start_on="human",
            allow_partial=False,
        )
        updates["llm_input_messages"] = trimmed  # what the model sees this step
        return updates

    return pre_model_hook
