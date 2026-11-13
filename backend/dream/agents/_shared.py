"""Shared agent infrastructure: checkpointer provider + a compaction/steer pre-model hook.

Compaction follows ScopeWeaver's approach: when the conversation outgrows the token
budget, the older prefix is SUMMARIZED by the LLM into a running summary (information
is condensed, not discarded) and the most recent turns are kept raw. The summary is
held per intent run and only re-generated when new history crosses the budget again,
so the stable system+summary prefix stays prefix-cache friendly.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Callable, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver

from ..config import CONFIG
from ..llm import get_model
from ..message_history import complete_invalid_tool_calls

log = logging.getLogger("dream.compaction")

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
# 4 chars/token of prose that count_tokens_approximately assumes.
_CHARS_PER_TOKEN = 2.5


def _msg_tokens(msg) -> int:
    total = 0
    content = getattr(msg, "content", msg)
    if isinstance(content, str):
        total += len(content)
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, str):
                total += len(part)
            elif isinstance(part, dict):
                total += len(str(part.get("text") or part.get("content") or ""))
                if part.get("type") == "tool_use":
                    total += len(json.dumps(part.get("input") or {}, ensure_ascii=False))
    # Batch scripts/commands live in tool_call args, not content — count them too.
    for call in getattr(msg, "tool_calls", None) or []:
        total += len(json.dumps(call.get("args") or {}, ensure_ascii=False)) + len(call.get("name") or "")
    return int(total / _CHARS_PER_TOKEN)


def _count_tokens(messages) -> int:
    return sum(_msg_tokens(m) for m in messages)


_SUMMARIZER_SYSTEM = (
    "You compact a penetration-testing worker's conversation history into a running summary. "
    "Merge the existing summary with the new segment. Preserve, concisely: the assigned intent; "
    "assets, endpoints, credentials and versions discovered; payloads/commands tried and their "
    "results; dead-ends and what was ruled out; facts/findings already saved (with IDs if shown); "
    "and the current state and next step. Drop verbatim tool output and repetition. Write a dense "
    "factual summary, not commentary. Keep it under 400 words."
)

_SEGMENT_CHAR_LIMIT = 400      # per-message rendering cap fed to the summarizer
_SUMMARY_INPUT_CHARS = 24000   # bound the summarizer's own input
_SUMMARIZE_TIMEOUT = 45.0
_FALLBACK_CHARS = 4000


def _render_segment(messages) -> str:
    lines = []
    for msg in messages:
        role = getattr(msg, "type", "unknown")
        content = getattr(msg, "content", "")
        if isinstance(content, list):
            content = " ".join(
                str(p.get("text") or p.get("content") or "") if isinstance(p, dict) else str(p)
                for p in content)
        text = str(content).strip()
        calls = getattr(msg, "tool_calls", None) or []
        if calls:
            rendered = "; ".join(
                f"{c.get('name')}({json.dumps(c.get('args') or {}, ensure_ascii=False)})" for c in calls)
            text = (text + " " if text else "") + "calls " + rendered
        if len(text) > _SEGMENT_CHAR_LIMIT:
            text = text[:_SEGMENT_CHAR_LIMIT] + "…"
        if text:
            lines.append(f"[{role}] {text}")
    segment = "\n".join(lines)
    if len(segment) > _SUMMARY_INPUT_CHARS:
        segment = segment[:_SUMMARY_INPUT_CHARS] + "\n…[segment truncated]"
    return segment


def _fallback_summary(existing: str, messages) -> str:
    merged = (existing + "\n" if existing else "") + _render_segment(messages)
    return merged[-_FALLBACK_CHARS:]


async def _summarize(existing: str, prefix: list) -> str:
    segment = _render_segment(prefix)
    if not segment.strip():
        return existing
    user = f"Existing summary:\n{existing or '(none)'}\n\nNew segment to merge:\n{segment}"
    try:
        async with asyncio.timeout(_SUMMARIZE_TIMEOUT):
            resp = await get_model().ainvoke(
                [SystemMessage(_SUMMARIZER_SYSTEM), HumanMessage(user)])
        text = getattr(resp, "text", None)
        if callable(text) and not isinstance(text, str):  # older langchain-core: text() method
            text = text()
        if text is None:
            text = resp.content
        text = str(text).strip()
        if text:
            return text
    except Exception:  # noqa: BLE001 — compaction must never crash the worker
        log.warning("compaction summarizer failed; using deterministic fallback", exc_info=True)
    return _fallback_summary(existing, prefix)


def _clean_start(messages, idx: int) -> int:
    # Never begin the kept window on an orphan ToolMessage (its AIMessage parent was folded).
    while idx < len(messages) and getattr(messages[idx], "type", None) == "tool":
        idx += 1
    return idx


def _with_summary(summary: str, messages: list) -> list:
    if summary:
        return [HumanMessage("[Compacted history summary]\n" + summary)] + list(messages)
    return list(messages)


async def _compact(messages: list, state: dict, budget: int) -> list:
    """Return the messages to send to the model: running summary + a raw recent window.

    state = {"summary": str, "watermark": int} persists across steps of one intent run;
    messages[:watermark] is already folded into the summary. Never returns an empty list.
    """
    watermark = state["watermark"]
    active = messages[watermark:]
    if not active:
        return [HumanMessage(state["summary"] or "[Continuing the assigned intent.]")]
    if _count_tokens(active) <= budget:
        return _with_summary(state["summary"], active)
    # Over budget: keep ~60% of the budget as raw recent turns, summarize the older rest.
    keep = max(1, int(budget * 0.6))
    idx, acc = len(active), 0
    while idx > 0:
        acc += _msg_tokens(active[idx - 1])
        if acc > keep:
            break
        idx -= 1
    idx = _clean_start(active, idx)
    prefix, recent = active[:idx], active[idx:]
    if prefix:
        state["summary"] = await _summarize(state["summary"], prefix)
        state["watermark"] = watermark + idx
    if not recent:
        recent = [HumanMessage("[Continuing the assigned intent.]")]
    return _with_summary(state["summary"], recent)


def make_pre_model_hook(drain_steer: Optional[Callable[[], Optional[str]]] = None,
                        *, store=None, intent_id=None):
    """A pre-model hook that (1) injects queued planner steering and (2) compacts history.

    Returns a hook usable as create_react_agent(pre_model_hook=...). Compaction summarizes
    the older history into a running summary and keeps recent turns raw, sending the result
    via `llm_input_messages` without mutating stored checkpoint state. Workers with a Store
    also pull operator commands from DB; stable message IDs let restored synchronous
    checkpoints deduplicate corrections.
    """
    compaction = {"summary": "", "watermark": 0}

    async def pre_model_hook(state):
        messages = complete_invalid_tool_calls(state["messages"])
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
        updates["llm_input_messages"] = await _compact(messages, compaction, CONFIG.compaction_tokens)
        return updates

    return pre_model_hook
