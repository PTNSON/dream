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
    async def add_intent(summary: str, parent_ids: Optional[list[StrictInt]] = None, priority: int = 0,
                         exposure_id: Optional[StrictInt] = None) -> str:
        try:
            nid = await store.add_intent(summary, parent_ids, priority, exposure_id)
        except ValueError as exc:
            return f"[rejected] {exc}"
        return f"intent #{nid} queued: {summary}" + (f" (exposure #{exposure_id})" if exposure_id else "")

    async def list_attack_surface(test_status: str = "untested", min_score: StrictInt = 0,
                                  tech: Optional[str] = None, limit: StrictInt = 20) -> list | dict:
        try:
            rows = await store.list_exposures(test_status=test_status or None, min_score=min_score,
                                              tech=tech, limit=max(1, min(limit, 100)))
        except ValueError as exc:
            return {"error": str(exc)}
        keep = ("id", "identifier", "method", "asset_type", "exposure_score", "auth_required", "params",
                "tech_stack", "test_status", "findings_count", "source")
        return [{k: r[k] for k in keep} | {"risk_factors": [f["factor"] for f in r["risk_factors"]]}
                for r in rows]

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
            description="Queue a new exploit branch (one-sentence direction) for a worker. Pass exposure_id "
                        "when the branch attacks one attack-surface exposure (EntryPoint); the worker then "
                        "receives that exposure's URL, method, params and auth state."),
        StructuredTool.from_function(coroutine=list_attack_surface, name="list_attack_surface",
            description="Page this campaign's attack-surface exposures, riskiest first. Filter by test_status "
                        "(untested|queued|testing|tested|exploited|ignored; default untested; empty for all), "
                        "min_score 0-100 and tech. Use the id as add_intent's exposure_id."),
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


# ---- WORKER: write surface/facts/findings; read other workers' traces ----
def make_worker_graph_tools(store: Store, intent_id: int, worker: str,
                            on_finding: Optional[Callable[[str], None]] = None,
                            on_finding_recorded: Optional[Callable[[int, str], None]] = None,
                            workdir: Optional[str] = None) -> list:
    async def register_surface_exposure(url: str, method: str = "GET", asset_type: str = "endpoint",
                                        params: Optional[list[str]] = None, auth_required: Optional[bool] = None,
                                        tech_stack: Optional[list[str]] = None) -> str:
        target = await store.campaign_target()
        if target is None:
            return "[rejected] this campaign has no attack-surface target"
        try:
            if not (await store.scope_policy()).allows_url(url):
                return f"[rejected] {url} is outside this campaign's authorized scope"
            exposure = await store.add_exposure(
                target["id"], url, method=method, asset_type=asset_type, params=params or [],
                auth_required=auth_required, tech_stack=tech_stack or [], source="agent_runtime")
        except ValueError as exc:
            return f"[rejected] {exc}"
        if exposure["created"]:
            return (f"exposure #{exposure['id']} registered ({exposure['identifier']}, score "
                    f"{exposure['exposure_score']}); the planner will schedule it")
        return f"exposure #{exposure['id']} already on the surface; details refreshed (score {exposure['exposure_score']})"

    async def record_fact(summary: str, detail: str = "", confidence: str = "observed",
                         evidence: str = "") -> str:
        try:
            nid = await store.record_fact(intent_id, summary, detail, confidence, evidence)
        except ValueError as exc:
            return f"[rejected] {exc}"
        await store.append_activity(worker, "result", summary, detail, node_id=intent_id)
        return f"fact #{nid} recorded"

    async def report_finding(title: str, detail: str = "", severity: str = "", poc: str = "",
                            cvss_vector: str = "",
                            traffic_refs: Optional[list[TrafficRef]] = None,
                            trace_refs: Optional[list[TraceRef]] = None) -> str:
        try:
            nid = await store.report_finding(intent_id, title, detail, severity, poc, cvss_vector,
                                             traffic_refs=ref_dicts(traffic_refs),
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

    graph_tools = [
        StructuredTool.from_function(coroutine=register_surface_exposure, name="register_surface_exposure",
            description="Add a newly discovered, in-scope web surface (endpoint, API route, JS route, API doc, "
                        "exposed file, auth surface) to the campaign's attack surface. asset_type is one of "
                        "endpoint|api_route|js_route|api_doc|exposed_file|auth_surface|static_asset; params are "
                        "input parameter names; auth_required true/false if you observed it. It is scored "
                        "automatically and queued as untested for the planner."),
        StructuredTool.from_function(coroutine=record_fact, name="record_fact",
            description="Record a conclusion/fact for your intent. Consolidate into one fact where possible. "
                        "It is linked to your intent's exposure automatically."),
        StructuredTool.from_function(coroutine=report_finding, name="report_finding",
            description="Report a confirmed, reproduced issue with evidence/PoC. Pass a cvss_vector: a CVSS "
                        "3.1 base vector string 'CVSS:3.1/AV:/AC:/PR:/UI:/S:/C:/I:/A:' — AV (attack vector) "
                        "N/A/L/P, AC (complexity) L/H, PR (privileges) N/L/H, UI (user interaction) N/R, S "
                        "(scope) U/C, and C/I/A (confidentiality/integrity/availability impact) H/L/N. Severity "
                        "is computed from it, so set the metrics to match what you actually achieved; an invalid "
                        "vector rejects the report. It is linked to your intent's exposure, which becomes exploited. "
                        "Optionally bind inspected traffic_refs/"
                        "trace_refs in reproduction order; see bind_finding_evidence. Traffic is optional; do "
                        "not guess IDs or repeat probes just for capture."),
        StructuredTool.from_function(coroutine=search_worker_traces, name="search_worker_traces",
            description="Search other workers' stored observations in THIS task before repeating work. "
                        "Use returned node_id and id with get_worker_trace for full stored details."),
        StructuredTool.from_function(coroutine=node_detail, name="node_detail",
            description="Read this task's node payload, state, lineage and exposure_id."),
        StructuredTool.from_function(coroutine=list_findings, name="list_findings",
            description="Check this task's existing findings before reporting a duplicate. Inspect state "
                        "and node_detail; a similar title alone does not establish duplication."),
        _trace_tool(store, workdir),
        StructuredTool.from_function(coroutine=ask_side_question, name="ask_side_question",
            description="Ask a focused sub-question answered in a separate context budget."),
    ]
    if isinstance(store, Store):
        from .context import make_context_tools
        graph_tools += make_context_tools(store)
    return graph_tools + make_traffic_tools(store, workdir) + make_finding_evidence_tools(store, writable=True)
