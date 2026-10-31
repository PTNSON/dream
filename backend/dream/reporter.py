"""Run a bounded report-writing session; CLI and automatic reporting share this path."""
from __future__ import annotations

import asyncio
import json

from langchain_core.messages import HumanMessage, ToolMessage

from .agents import build_reporter_agent
from .config import CONFIG
from .storage import Store


async def synthesize_finding_report(store: Store, finding_id: int) -> str:
    finding = await store.get_finding(finding_id)
    if not finding or finding["state"] != "confirmed":
        raise ValueError(f"confirmed finding #{finding_id} not found in task #{store.exp_id}")
    payload = {k: v for k, v in finding["payload"].items() if k != "report"}
    prompt = (f"Document finding #{finding_id}: {payload.get('title', '')}\n"
              f"Task ID: {store.exp_id}\nPayload: {json.dumps(payload, ensure_ascii=False)}")
    agent = build_reporter_agent(store, finding_id)
    result = await asyncio.wait_for(
        agent.ainvoke({"messages": [HumanMessage(prompt)]},
                      config={"recursion_limit": CONFIG.max_turns}),
        timeout=CONFIG.report_timeout_seconds,
    )
    # An assistant's final prose (or an older stored report) is not proof of a save.
    saved = any(isinstance(m, ToolMessage) and m.name == "update_finding_report"
                and m.content == f"report saved for finding #{finding_id}"
                for m in result.get("messages", []))
    if not saved:
        raise RuntimeError(f"reporter did not save a report for finding #{finding_id}")
    updated = await store.get_finding(finding_id)
    markdown = (updated or {}).get("payload", {}).get("report")
    if not isinstance(markdown, str) or not markdown.strip():
        raise RuntimeError(f"no saved report for finding #{finding_id}")
    return markdown
