<!-- Generated: 2026-11-22 | backend/ (Python 3, FastAPI + asyncio engine) | ~750 tokens -->
# Backend

Entry: `backend/dream/main.py` (CLI: --goal/--retest/--report) and
`backend/api/main.py` (FastAPI dashboard/control API). Config: `dream/config.py`
(env-driven CONFIG). Image: Kali-based, bundled pentest CLI toolchain.

## API routers (api/main.py include_router)
registry · tasks · graphs · asset_management · data · traffic · events ·
operations · task_chat · overview · interception · governance · findings
(each `api/<name>.py`; auth token from bootstrap).

## Engine & agents
- engine/engine.py — orchestrator (planner loop + N worker loops + deadline).
- agents/{planner,worker,goals,retester,reporter,mainagent,coldcompactor}.py
- agents/_shared.py — compaction pre-model hook (DREAM_COMPACTION_TOKENS).
- agent_runtime.py — builds react agents, wires ToolNode + interceptor (L245).

## Tools (dream/tools/, wired per-run to DREAM_WORKDIR)
- shell.py `run_command` (proxy-captured, guard-gated) · fs.py (read/write/edit/
  glob/grep) · web.py (http_request scope-checked, web_fetch, web_search).
- graph.py — worker writeback: insert_asset / record_fact / report_finding
  (traffic_refs) / search_worker_traces. goals.py — add_intent/prove_goal/todo.
- skill.py — `skill` meta-tool (loads SKILL.md on demand, per-agent visibility).
- _harden.py, _spill.py (large output → file+pointer), domain/ (example tools).

## Runtime subsystems
mcp_runtime.py (lazy MCP bind, names-only) · browser_runtime.py (Playwright MCP) ·
proxy.py (mitmproxy evidence) · guard.py · interception.py · recovery.py (owner
fencing) · skillkit.py (SKILL.md registry, process-cached) · llm.py (init_chat_model
+ retry/fallbacks; OpenAI-compatible gateways via DREAM_LLM_BASE_URL).

## Storage (dream/storage/, Store = facade of per-concern mixins)
exploration · assets · companies · coldgraph · evidence · finding_evidence ·
retest · interception · asset_blocking · skills · traces · report · sources ·
constraints · db.py (pool+seed). One Store instance per exploration (task).
Schema: `backend/schema.sql` (idempotent; restart = migrate). See [data.md](data.md).
