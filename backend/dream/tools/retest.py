"""Retester-agent tools: conclude a retest + the bound domain tools (to reproduce)."""
from __future__ import annotations

from typing import Callable, Optional

from langchain_core.tools import StructuredTool

from ..storage import Store


def make_retester_tools(store: Store, finding_id: int, domain_tools: list,
                        on_conclude: Optional[Callable[[str], None]] = None) -> list:
    async def conclude_retest(conclusion: str, detail: str = "") -> str:
        """conclusion: reproducible | fixed | cannot_confirm."""
        if conclusion not in ("reproducible", "fixed", "cannot_confirm"):
            return "conclusion must be reproducible | fixed | cannot_confirm"
        rid = await store.add_retest(finding_id, conclusion, detail)
        if on_conclude is not None:
            on_conclude(conclusion)
        return f"retest #{rid} recorded: {conclusion}"

    return [
        StructuredTool.from_function(coroutine=conclude_retest, name="conclude_retest",
            description="Record the retest conclusion for the finding, then stop."),
    ] + domain_tools
