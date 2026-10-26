"""Graph-interaction tools — what makes a create_react_agent WRITE INTO THE GRAPH.

Tools are built by factory functions so each agent invocation gets tools bound to its own
store + owning node (the planner binds to the task root; a worker binds to its claimed
intent). This closure-binding gives each run its own tool set.
"""
from __future__ import annotations

from typing import Callable, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import StructuredTool

from ..llm import get_model
from ..storage import Store

_ASSET_TYPES = {"root_domain", "subdomain", "ip", "service", "endpoint"}

_SIDE_SYSTEM = (
    "You answer ONE focused sub-question for a testing worker, concisely and factually. "
    "You have no tools and no access to the task graph; rely on general knowledge. "
    "If unsure, say so briefly. Answer in a few sentences."
)


# ---- PLANNER: read the graph, generate intents, judge goals, keep a todolist ----
def make_planner_tools(
    store: Store,
    kill_work: Optional[Callable[[int, str], str]] = None,
    steer_work: Optional[Callable[[int, str], str]] = None,
) -> list:
    async def add_intent(summary: str, asset_ids: Optional[list[int]] = None,
                         parent_ids: Optional[list[int]] = None, priority: int = 0) -> str:
        nid = await store.add_intent(summary, asset_ids, parent_ids, priority)
        return f"intent #{nid} queued: {summary}"

    async def prove_goal(goal_id: int, reason: str, evidence_id: Optional[int] = None) -> str:
        ok = await store.prove_goal(goal_id, evidence_id, reason)
        return f"goal #{goal_id} marked met" if ok else f"goal #{goal_id} was not open"

    async def todo_write(items: list[dict]) -> str:
        """items: a list of {content, status} where status is pending|in_progress|completed."""
        await store.write_todos(items)
        return f"todolist updated ({len(items)} items)"

    async def graph_overview() -> dict:
        return await store.graph_overview()

    async def node_detail(node_id: int) -> dict:
        return await store.node_detail(node_id) or {"error": "not found"}

    async def list_facts(limit: int = 20) -> list:
        return await store.list_facts(limit)

    async def list_findings(limit: int = 20) -> list:
        return await store.list_findings(limit)

    async def list_assets(limit: int = 50) -> list:
        return await store.list_assets(limit)

    async def expand_digest(digest_id: int) -> list:
        """Restore the detail of cold nodes a digest folded (from graph_overview.digests)."""
        return await store.expand_digest(digest_id)

    tools = [
        StructuredTool.from_function(coroutine=add_intent, name="add_intent",
            description="Queue a new exploration intent (one-sentence direction) for a worker."),
        StructuredTool.from_function(coroutine=prove_goal, name="prove_goal",
            description="Mark a goal met when a fact/finding proves it. Completes the task when it is the last goal."),
        StructuredTool.from_function(coroutine=todo_write, name="todo_write",
            description="Replace the shared planning todolist (one step per dependent chain stage)."),
        StructuredTool.from_function(coroutine=graph_overview, name="graph_overview",
            description="Return the current situation snapshot (already prefetched into your prompt)."),
        StructuredTool.from_function(coroutine=node_detail, name="node_detail",
            description="Fetch one node's full payload by id."),
        StructuredTool.from_function(coroutine=list_facts, name="list_facts",
            description="List recent facts (newest first)."),
        StructuredTool.from_function(coroutine=list_findings, name="list_findings",
            description="List reported findings (newest first)."),
        StructuredTool.from_function(coroutine=expand_digest, name="expand_digest",
            description="Expand a cold-node digest (from graph_overview.digests) to its members."),
        StructuredTool.from_function(coroutine=list_assets, name="list_assets",
            description="List assets THIS task has discovered (scoped to this task)."),
    ]

    # Control over running workers (wired by the engine). Omitted if unavailable.
    if kill_work is not None:
        async def kill_work_tool(intent_id: int, reason: str = "") -> str:
            """Terminate a running worker whose direction is entirely wrong."""
            return kill_work(int(intent_id), reason)

        tools.append(StructuredTool.from_function(coroutine=kill_work_tool, name="kill_work",
            description="Stop a running worker by intent id (its results are discarded, state=stopped)."))

    if steer_work is not None:
        async def steer_work_tool(intent_id: int, message: str) -> str:
            """Inject a mid-run course-correction into a running worker; it re-plans."""
            return steer_work(int(intent_id), message)

        tools.append(StructuredTool.from_function(coroutine=steer_work_tool, name="steer_work",
            description="Send a live correction to a running worker; delivered before its next step."))

    return tools


# ---- WORKER: write assets/facts/findings; read other workers' traces ----
def make_worker_graph_tools(store: Store, intent_id: int, worker: str,
                            on_finding: Optional[Callable[[str], None]] = None) -> list:
    async def insert_asset(type: str, payload: dict) -> str:
        """type is one of root_domain|subdomain|ip|service|endpoint."""
        if type not in _ASSET_TYPES:
            return (f"[rejected] '{type}' is not a valid asset type. Use one of "
                    f"{sorted(_ASSET_TYPES)}. For credentials/versions/fingerprints/other "
                    "observations use record_fact instead.")
        aid = await store.insert_asset(type, payload, owner_node=intent_id)
        return f"asset #{aid} ({type}) saved"

    async def record_fact(summary: str, detail: str = "", confidence: str = "observed",
                         evidence: str = "") -> str:
        nid = await store.record_fact(intent_id, summary, detail, confidence, evidence)
        await store.append_activity(worker, "result", summary, detail, node_id=intent_id)
        return f"fact #{nid} recorded"

    async def report_finding(title: str, detail: str = "", severity: str = "", poc: str = "") -> str:
        nid = await store.report_finding(intent_id, title, detail, severity, poc)
        await store.append_activity(worker, "result", f"FINDING: {title}", detail, node_id=intent_id)
        if on_finding is not None:
            on_finding(title)  # wake the planner mid-flight (do not wait for the worker to finish)
        return f"finding #{nid} reported"

    async def search_worker_traces(query: str, limit: int = 10) -> list:
        """Keyword-search OTHER workers' process steps (your own intent is excluded)."""
        return await store.search_worker_traces(query, exclude_intent=intent_id, limit=limit)

    async def traffic_search(query: str, limit: int = 3) -> list:
        """Search THIS task's already-captured traffic (url/response body). Returns lightweight
        index rows (id/method/url/status/resp_len, NO body), 3 by default — cheap to call BEFORE
        re-requesting a URL. Reuse an existing response via traffic_get instead of re-sending."""
        return await store.search_evidence(query, limit=limit)

    async def traffic_get(evidence_id: int) -> dict:
        """Retrieve the full request+response of one captured flow (no re-sending)."""
        return await store.get_evidence(int(evidence_id)) or {"error": "not found in this task"}

    async def ask_side_question(question: str) -> str:
        """Ask a focused sub-question in a SEPARATE context (does not pollute this run)."""
        resp = await get_model().ainvoke(
            [SystemMessage(_SIDE_SYSTEM), HumanMessage(question)])
        return resp.text() if hasattr(resp, "text") else str(resp.content)

    graph_tools = [
        StructuredTool.from_function(coroutine=insert_asset, name="insert_asset",
            description="Save a newly discovered asset to the global asset graph (dedup is automatic)."),
        StructuredTool.from_function(coroutine=record_fact, name="record_fact",
            description="Record a conclusion/fact for your intent. Consolidate into one fact where possible."),
        StructuredTool.from_function(coroutine=report_finding, name="report_finding",
            description="Report a confirmed, reproduced issue with evidence/PoC."),
        StructuredTool.from_function(coroutine=search_worker_traces, name="search_worker_traces",
            description="Reuse other workers' in-process observations before repeating work."),
        StructuredTool.from_function(coroutine=traffic_search, name="traffic_search",
            description="Search traffic already captured in THIS task (url/body). Check before re-requesting a URL."),
        StructuredTool.from_function(coroutine=traffic_get, name="traffic_get",
            description="Get the full request+response of a captured flow by id (avoids re-sending)."),
        StructuredTool.from_function(coroutine=ask_side_question, name="ask_side_question",
            description="Ask a focused sub-question answered in a separate context budget."),
    ]
    return graph_tools
