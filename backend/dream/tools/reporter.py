"""Reporter tools: read recorded evidence and save a finding's Markdown report."""
from __future__ import annotations

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..storage import Store
from .finding_evidence import make_finding_evidence_tools


class ReportInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    finding_id: StrictInt = Field(gt=0, le=9223372036854775807)
    report_markdown: str
    evidence_version: StrictInt | None = Field(default=None, ge=0, le=9223372036854775807,
        description='The evidence version actually read; on conflict reread and regenerate, never guess.')


def make_reporter_tools(store: Store, finding_id: int | None = None) -> list:
    """Optionally bind writes and finding-detail reads to one assigned finding."""
    assigned_id = finding_id

    async def get_finding_detail(finding_id: int) -> dict:
        if assigned_id is not None and finding_id != assigned_id:
            return {"error": "use the assigned finding ID"}
        return await store.finding_report_context(finding_id) or {
            "error": "confirmed finding not found in this task"}

    async def update_finding_report(finding_id: int, report_markdown: str,
                                    evidence_version: int | None = None) -> str:
        if assigned_id is not None and finding_id != assigned_id:
            return "[rejected] use the assigned finding ID"
        try:
            saved = await store.update_finding_report(finding_id, report_markdown, evidence_version)
        except ValueError as exc:
            return f"[rejected] {exc}"
        if not saved:
            return "[rejected] confirmed finding not found in this task"
        return f"report saved for finding #{finding_id}"

    async def search_worker_traces(query: str, limit: int = 10) -> list:
        return await store.search_worker_traces(
            query, exclude_intent=None, limit=max(1, min(limit, 50)), include_detail=True)

    async def traffic_search(query: str, limit: int = 5) -> list:
        return await store.search_evidence(query, limit=max(1, min(limit, 50)))

    async def traffic_get(evidence_id: int) -> dict:
        return await store.get_evidence(evidence_id) or {"error": "evidence not found in this task"}

    return [
        StructuredTool.from_function(coroutine=get_finding_detail, name="get_finding_detail",
            description="Read the assigned confirmed finding, affected assets, source intent, lineage "
                        "and captured evidence IDs. All data belongs to this task."),
        StructuredTool.from_function(coroutine=update_finding_report, name="update_finding_report",
            args_schema=ReportInput,
            description="Save the full Markdown report for the assigned confirmed finding, then stop. "
                        "Pass the evidence_version actually read. Evidence changes reject the save: "
                        "reread and regenerate, never just replace the version. Omission with bindings "
                        "saves an unversioned report. Blank reports are rejected."),
        StructuredTool.from_function(coroutine=search_worker_traces, name="search_worker_traces",
            description="Search this task's recorded worker steps, including command output/detail. "
                        "An empty query lists recent steps; match node_id to the source intent."),
        StructuredTool.from_function(coroutine=traffic_search, name="traffic_search",
            description="Search this task's captured traffic by URL/response body. Returns evidence IDs; "
                        "use traffic_get for raw content. Task-wide traffic is not automatically finding evidence."),
        StructuredTool.from_function(coroutine=traffic_get, name="traffic_get",
            description="Read one stored HTTP request/response by evidence ID, without sending requests."),
    ] + make_finding_evidence_tools(store, assigned_id)
