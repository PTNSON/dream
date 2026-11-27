"""Graph-interaction tools — what makes a create_react_agent WRITE INTO THE GRAPH.

Tools are built by factory functions so each agent invocation gets tools bound to its own
store + owning node (the planner binds to the task root; a worker binds to its claimed
intent). This closure-binding gives each run its own tool set.
"""
from __future__ import annotations

from typing import Callable, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import StructuredTool
from pydantic import StrictInt

from ..llm import get_model
from ..storage import Store
from .traffic import make_traffic_tools
from .finding_evidence import TrafficRef, TraceRef, ref_dicts, make_finding_evidence_tools
from .task_inputs import TodoInput

_ASSET_TYPES = {"root_domain", "subdomain", "ip", "service", "endpoint"}


def _context_reader(store, context, local):
    return getattr(store, context if issubclass(type(store), Store) else local)

_SIDE_SYSTEM = (
    "You answer ONE focused sub-question for a testing worker, concisely and factually. "
    "You have no tools and no access to the task graph; rely on general knowledge. "
    "If unsure, say so briefly. Answer in a few sentences."
)


def _trace_tool(store: Store, workdir: Optional[str] = None):
    async def get_worker_trace(intent_id: StrictInt, after_id: StrictInt = 0,
                               limit: StrictInt = 20, query: str = "",
                               step_ids: Optional[list[StrictInt]] = None) -> dict:
        try:
            result = await _context_reader(store, 'context_worker_trace', 'get_worker_trace')(intent_id, after_id, limit, query, step_ids)
        except ValueError as exc:
            return {"error": str(exc)}
        if workdir:
            from ._spill import spill
            for step in result.get("steps") or []:
                detail = step.get("detail")
                if isinstance(detail, str):
                    step["detail"] = spill(detail, workdir, f"trace-{step['id']}")
        return result

    return StructuredTool.from_function(
        coroutine=get_worker_trace, name="get_worker_trace",
        description="Read THIS task's stored intent trace. Start with intent_id for a lightweight "
                    "index, optionally query by literal substring. Follow next_after_id while "
                    "has_more (limit up to 100). Use step_ids from that index or search_worker_traces "
                    "to read full stored detail for at most 5 steps; do not combine step_ids with "
                    "query/after_id. This reads recorded steps, not an unrecorded LLM transcript.")


# ---- PLANNER: read the graph, generate intents, judge goals, keep a todolist ----
def make_planner_tools(
    store: Store,
    kill_work: Optional[Callable[[int, str], str]] = None,
    steer_work: Optional[Callable[[int, str], str]] = None,
) -> list:
    async def add_intent(summary: str, asset_ids: Optional[list[int]] = None,
                         parent_ids: Optional[list[StrictInt]] = None, priority: int = 0) -> str:
        try:
            nid = await store.add_intent(summary, asset_ids, parent_ids, priority)
        except ValueError as exc:
            return f"[rejected] {exc}"
        return f"intent #{nid} queued: {summary}"

    async def prove_goal(goal_id: StrictInt, evidence_id: StrictInt, reason: str) -> str:
        try:
            ok = await store.prove_goal(goal_id, evidence_id, reason)
        except ValueError as exc:
            return f"[rejected] {exc}"
        return f"goal #{goal_id} marked met" if ok else f"goal #{goal_id} was not open"

    async def todo_write(items: list[TodoInput]) -> str:
        """items: a list of {content, status} where status is pending|in_progress|completed."""
        await store.write_todos([item.model_dump() for item in items])
        return f"todolist updated ({len(items)} items)"

    async def graph_overview() -> dict:
        return await _context_reader(store, 'context_overview', 'graph_overview')()

    async def node_detail(node_id: int) -> dict:
        try:
            return await _context_reader(store, 'context_node', 'node_detail')(node_id) or {"error": "not found"}
        except ValueError as error:
            return {'error': str(error)}

    async def list_facts(limit: int = 20) -> list:
        return await store.list_facts(limit)

    async def list_findings(limit: int = 20) -> list:
        return await store.list_findings(limit)

    async def list_assets(limit: int = 50, page: int = 1,
                          asset_type: Optional[str] = None) -> list:
        return await store.list_assets(limit, page, asset_type)

    async def list_untested_assets(page: int = 1, page_size: int = 50,
                                   asset_type: Optional[str] = None) -> dict:
        try:
            return await store.list_untested_assets(page, page_size, asset_type)
        except ValueError as exc:
            return {"error": str(exc)}

    async def expand_digest(digest_id: int) -> list:
        """Restore the detail of cold nodes a digest folded (from graph_overview.digests)."""
        return await store.expand_digest(digest_id)

    async def get_worker_output(intent_id: StrictInt) -> dict:
        try:
            return await _context_reader(store, 'context_worker_output', 'get_worker_output')(intent_id)
        except ValueError as exc:
            return {"error": str(exc)}

    async def search_worker_traces(query: str, limit: int = 10) -> list:
        return await store.search_worker_traces(query, limit=limit)

    tools = [
        StructuredTool.from_function(coroutine=add_intent, name="add_intent",
            description="Queue a new exploration intent (one-sentence direction) for a worker."),
        StructuredTool.from_function(coroutine=prove_goal, name="prove_goal",
            description="Prove an open goal with a required confirmed fact/finding node ID in THIS task "
                        "and a nonblank reason. Atomically saves proof, edge and goal state. "
                        "Use an exploration node ID, not a traffic/activity ID. Assess whether the "
                        "actual evidence satisfies the outcome; a valid ID alone is not proof of completeness."),
        StructuredTool.from_function(coroutine=todo_write, name="todo_write",
            description="Replace the shared planning todolist (one step per dependent chain stage)."),
        StructuredTool.from_function(coroutine=graph_overview, name="graph_overview",
            description="Return the current situation snapshot (already prefetched into your prompt)."),
        StructuredTool.from_function(coroutine=node_detail, name="node_detail",
            description="Fetch this task's node payload, parents/yields/from_intent, anchors and state."),
        StructuredTool.from_function(coroutine=list_facts, name="list_facts",
            description="List recent facts (newest first)."),
        StructuredTool.from_function(coroutine=list_findings, name="list_findings",
            description="List reported findings (newest first)."),
        StructuredTool.from_function(coroutine=expand_digest, name="expand_digest",
            description="Expand a cold-node digest (from graph_overview.digests) to its members."),
        StructuredTool.from_function(coroutine=list_assets, name="list_assets",
            description="Page through in-scope and task-anchored assets, including shared discoveries. "
                        "Includes tested, in_scope, and inherited flags; limit up to 100, page from 1."),
        StructuredTool.from_function(coroutine=list_untested_assets, name="list_untested_assets",
            description="Page through in-scope or task-anchored assets with no fact anchor in this task. "
                        "Use page (from 1), page_size (up to 100), and optional asset_type."),
        StructuredTool.from_function(coroutine=get_worker_output, name="get_worker_output",
            description="Read an intent's latest saved result, or text if no result, from THIS task. "
                        "Returns state and activity_id. This is recorded output, not a full transcript."),
        StructuredTool.from_function(coroutine=search_worker_traces, name="search_worker_traces",
            description="Search this task's recorded step summaries/output by literal substring. "
                        "Use node_id and id with get_worker_trace to read the stored details."),
        _trace_tool(store),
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

    if isinstance(store, Store):
        from .context import make_context_tools
        tools += make_context_tools(store)
    return tools


# ---- WORKER: write assets/facts/findings; read other workers' traces ----
def make_worker_graph_tools(store: Store, intent_id: int, worker: str,
                            on_finding: Optional[Callable[[str], None]] = None,
                            on_finding_recorded: Optional[Callable[[int, str], None]] = None,
                            workdir: Optional[str] = None) -> list:
    async def insert_asset(type: str = "", payload: Optional[dict] = None,
                           items: Optional[list[dict]] = None) -> str:
        """Save one asset (type + payload) or a batch (items=[{type, payload}, ...])."""
        if items is not None:
            if type or payload is not None:
                return "[rejected] pass either type+payload (single) or items (batch), not both."
            if not isinstance(items, list) or not items:
                return "[rejected] items must be a non-empty list of {type, payload} objects."
            if len(items) > 200:
                return "[rejected] batch too large; split into calls of at most 200 items."
            saved, rejected = [], []
            for i, item in enumerate(items):
                if not isinstance(item, dict):
                    rejected.append(f"item {i}: not an object")
                    continue
                t, p = item.get("type"), item.get("payload")
                if t not in _ASSET_TYPES:
                    rejected.append(f"item {i}: invalid type '{t}'")
                    continue
                if not isinstance(p, dict):
                    rejected.append(f"item {i}: payload must be an object")
                    continue
                try:
                    saved.append(await store.insert_asset(t, p, owner_node=intent_id))
                except ValueError as exc:
                    rejected.append(f"item {i}: {exc}")
            msg = f"{len(saved)} assets saved"
            if saved:
                msg += f" (ids: {', '.join(str(a) for a in saved[:50])}{'…' if len(saved) > 50 else ''})"
            if rejected:
                msg += f"; {len(rejected)} rejected: " + "; ".join(rejected[:5])
                if len(rejected) > 5:
                    msg += f" …(+{len(rejected) - 5} more)"
            return msg
        if not type or payload is None:
            return ("[rejected] pass type + payload for one asset, or "
                    "items=[{type, payload}, ...] for a batch.")
        if type not in _ASSET_TYPES:
            return (f"[rejected] '{type}' is not a valid asset type. Use one of "
                    f"{sorted(_ASSET_TYPES)}. For credentials/versions/fingerprints/other "
                    "observations use record_fact instead.")
        aid = await store.insert_asset(type, payload, owner_node=intent_id)
        return f"asset #{aid} ({type}) saved"

    async def record_fact(summary: str, detail: str = "", confidence: str = "observed",
                         evidence: str = "", asset_ids: Optional[list[StrictInt]] = None) -> str:
        try:
            nid = await store.record_fact(intent_id, summary, detail, confidence, evidence,
                                          asset_ids=asset_ids)
        except ValueError as exc:
            return f"[rejected] {exc}"
        await store.append_activity(worker, "result", summary, detail, node_id=intent_id)
        return f"fact #{nid} recorded"

    async def report_finding(title: str, detail: str = "", severity: str = "", poc: str = "",
                            cvss_vector: str = "",
                            asset_ids: Optional[list[StrictInt]] = None,
                            traffic_refs: Optional[list[TrafficRef]] = None,
                            trace_refs: Optional[list[TraceRef]] = None) -> str:
        try:
            nid = await store.report_finding(intent_id, title, detail, severity, poc, cvss_vector,
                                             asset_ids=asset_ids, traffic_refs=ref_dicts(traffic_refs),
                                             trace_refs=ref_dicts(trace_refs))
        except ValueError as exc:
            return f"[rejected] {exc}"
        await store.append_activity(worker, "result", f"FINDING: {title}", detail, node_id=intent_id)
        if on_finding is not None:
            on_finding(title)  # wake the planner mid-flight (do not wait for the worker to finish)
        if on_finding_recorded is not None:
            on_finding_recorded(nid, title)  # exact committed node ID, never infer it from a title
        return f"finding #{nid} reported"

    async def search_worker_traces(query: str, limit: int = 10) -> list:
        """Keyword-search OTHER workers' process steps (your own intent is excluded)."""
        return await store.search_worker_traces(query, exclude_intent=intent_id, limit=limit)



    async def ask_side_question(question: str) -> str:
        """Ask a focused sub-question in a SEPARATE context (does not pollute this run)."""
        resp = await get_model().ainvoke(
            [SystemMessage(_SIDE_SYSTEM), HumanMessage(question)])
        return resp.text() if hasattr(resp, "text") else str(resp.content)

    async def node_detail(node_id: StrictInt) -> dict:
        try:
            return await _context_reader(store, 'context_node', 'node_detail')(node_id) or {"error": "not found in this task"}
        except ValueError as error:
            return {'error': str(error)}

    async def list_findings(limit: int = 20) -> list:
        return await store.list_findings(max(1, min(limit, 100)))

    async def list_assets(limit: int = 50, page: int = 1,
                          asset_type: Optional[str] = None) -> list:
        return await store.list_assets(max(1, min(limit, 100)), page, asset_type)

    graph_tools = [
        StructuredTool.from_function(coroutine=insert_asset, name="insert_asset",
            description="Save newly discovered assets to the global asset graph (dedup is automatic). "
                        "Single: type (root_domain|subdomain|ip|service|endpoint) + payload. "
                        "Batch: items=[{type, payload}, ...] — when a command reveals many new assets "
                        "(endpoints, subdomains, services), save them ALL in one batch call before "
                        "moving on; discovered assets serve the whole task, so saving them is "
                        "expected in any intent, not scope creep."),
        StructuredTool.from_function(coroutine=record_fact, name="record_fact",
            description="Record a conclusion/fact for your intent. Consolidate into one fact where possible. "
                        "Pass asset_ids for only the assets this result concerns, from your intent's "
                        "asset_ids or insert_asset's returned ID. Omitted/null or [] creates no asset "
                        "anchors; IDs must already belong to this task. Do not copy all intent assets blindly."),
        StructuredTool.from_function(coroutine=report_finding, name="report_finding",
            description="Report a confirmed, reproduced issue with evidence/PoC. Pass a cvss_vector: a CVSS "
                        "3.1 base vector string 'CVSS:3.1/AV:/AC:/PR:/UI:/S:/C:/I:/A:' — AV (attack vector) "
                        "N/A/L/P, AC (complexity) L/H, PR (privileges) N/L/H, UI (user interaction) N/R, S "
                        "(scope) U/C, and C/I/A (confidentiality/integrity/availability impact) H/L/N. Severity "
                        "is computed from it, so set the metrics to match what you actually achieved; an invalid "
                        "vector rejects the report. Pass asset_ids for only the affected assets, from your "
                        "intent's asset_ids or insert_asset's returned ID. Omitted/null or [] creates no asset "
                        "anchors; IDs must already belong to this task. Optionally bind inspected traffic_refs/"
                        "trace_refs in reproduction order; see bind_finding_evidence. Traffic is optional; do "
                        "not guess IDs or repeat probes just for capture."),
        StructuredTool.from_function(coroutine=search_worker_traces, name="search_worker_traces",
            description="Search other workers' stored observations in THIS task before repeating work. "
                        "Use returned node_id and id with get_worker_trace for full stored details."),
        StructuredTool.from_function(coroutine=node_detail, name="node_detail",
            description="Read this task's node payload, state, lineage and asset IDs."),
        StructuredTool.from_function(coroutine=list_findings, name="list_findings",
            description="Check this task's existing findings before reporting a duplicate. Inspect state "
                        "and node_detail; a similar title alone does not establish duplication."),
        StructuredTool.from_function(coroutine=list_assets, name="list_assets",
            description="Look up in-scope shared or task-anchored asset IDs, page by page. "
                        "Do not invent IDs or treat every listed asset as tested."),
        _trace_tool(store, workdir),
        StructuredTool.from_function(coroutine=ask_side_question, name="ask_side_question",
            description="Ask a focused sub-question answered in a separate context budget."),
    ]
    if isinstance(store, Store):
        from .context import make_context_tools
        graph_tools += make_context_tools(store)
    return graph_tools + make_traffic_tools(store, workdir) + make_finding_evidence_tools(store, writable=True)
