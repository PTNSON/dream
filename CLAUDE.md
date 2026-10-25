# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

**Dream** is a Python/LangGraph planner/worker multi-agent engine for _authorized_ security
testing, driven by two persistent graphs in Postgres.

> This is a security-testing framework. The code assumes it is only ever pointed at targets
> the operator owns or is explicitly authorized to test. Scope is enforced at the tool layer
> (`http_request` refuses out-of-scope hosts), not just in prompts.

## Commands

The backend lives in `backend/`; run everything from there (or via Docker from the repo root).

```bash
# Docker lab (recommended — bundles toolchain + an OWASP Juice Shop target)
docker compose up -d db juice          # Postgres + lab target
docker compose build dream
docker compose run --rm dream python -m dream.main --goal "<objective>" --desc "<scope/notes>"

# Local (no Docker)
cd backend && python -m venv .venv && . .venv/bin/activate   # .venv\Scripts\activate on Windows
pip install -r requirements.txt
python -m dream.main --goal "<objective>" --desc "<scope>"   # needs Postgres + an API key in .env
```

CLI entrypoint is `python -m dream.main`:

- Run a task: `--goal` (required) `--desc` `--workers N`
- Re-verify a finding: `--retest <finding_id> --task <exploration_id>`
- Export a report: `--report <exploration_id> --format md|json [--out file]`

There is **no test suite** and no lint config. `--retest` is the closest thing to a
verification harness (it re-runs a finding → reproducible / fixed / cannot_confirm).

Config is entirely env-driven — see `.env.example` and `backend/dream/config.py` (`CONFIG`).
Key switches: `DREAM_MODEL` (+ `DREAM_MODEL_FALLBACKS`), `DREAM_WORKERS`, `DREAM_CMD_ENABLED`/
`DREAM_CMD_MODE` (the shell guard), `DREAM_CHECKPOINTER=postgres`, `DREAM_PROXY`, `DREAM_WEBSEARCH`.

## Architecture

The system is **two layers that must not be confused**:

1. **The engine** (`dream/engine/engine.py`) is a plain **asyncio orchestrator**, _not_ a
   LangGraph graph:
   - One **planner loop** wakes on a graph-change edge _or_ a heartbeat, debounces a burst
     (`DREAM_DEBOUNCE`, 0.8s) into a single round, and runs the planner agent fresh each round.
   - N **worker loops** each atomically claim one open intent (`UPDATE … FOR UPDATE SKIP
LOCKED` — one worker per intent) and run the worker agent.
   - Worker write-backs re-wake the planner → the event-driven exploration loop.
   - A **deadline coordinator** stops dispatch and forces a settlement round when the task
     budget expires; per-intent timeouts force a settlement turn so found facts are saved.
   - **Stop condition**: planner proves the last goal, or the frontier empties with goals met.

2. **The agents** (`dream/agents/`) are each a LangGraph `create_react_agent` — one
   reason→tool loop. planner / worker / goals / retester. Their system prompts live in
   `dream/prompts/`; the strict role separation they encode is load-bearing — do not casually
   shorten them. Prompts are also stored DB-editable
   in `agent_prompts` (seeded from the code constants) and tunable at runtime via `set_prompt`.

### The two graphs (Postgres)

`schema.sql` is idempotent ("restart = migrate"). The `Store` class (`dream/storage/__init__.py`)
is a **facade assembled from per-concern mixins** — add a storage concern by writing a mixin
file and adding it to the `Store` bases. One `Store` instance is scoped to one exploration (task).

- **Exploration graph** (`storage/exploration.py`) — intents/facts; "how far it's been explored".
  The shared multi-round todolist (`planner_todos`) walks dependent chains step by step.
- **Asset graph** (`storage/assets.py`, `company.py`) — a real hierarchy (root_domain →
  subdomain → service → endpoint; ip → service), with code-computed dedup keys and company
  ownership via `company_scope`. `graph_overview` reports coverage {in_scope, tested, pct}.
- **Cold-graph digest** (`storage/coldgraph.py`) — settled nodes go cold and fold into a
  `digest` node so planner context stays small as the graph grows.

### Agent tooling

Tools live in `dream/tools/` and are wired per-run to a confined working directory
(`DREAM_WORKDIR`/`dream-work/exp<id>`). Graph-writeback tools (`tools/graph.py`, `goals.py`)
are how agents mutate the two graphs. Generic capability tools: `fs.py` (read/write/edit/list

- glob/grep for planner only), `shell.py` (`run_command`), `web.py` (`http_request`,
  `web_fetch`, optional `web_search`), `tools/domain/` (example domain tools).

* **`run_command` is gated by the Guard** (`dream/guard.py`): a hard denylist plus a mode —
  `approve` (operator OKs each command, default), `deny`, or `allow` (isolated labs only).
  Enabled by default (`DREAM_CMD_ENABLED=1`); the Guard is the safety gate.
* **Skills** (`skillkit.py`, `tools/skill.py`) are on-disk bundles (`skills/<name>/SKILL.md`
  - `scripts/`) surfaced via the `skill` meta-tool; per-agent visibility in `skill_visibility`.
    `api-recon` is seeded visible to the worker.
* **Recording proxy** (`proxy.py`, mitmproxy) captures all tool traffic as evidence when
  `DREAM_PROXY=1`; it falls back to tool-layer evidence (`storage/evidence.py`) if it can't start.
* Large tool output **spills** to a file + pointer rather than truncating (`tools/_spill.py`).

### LLM layer

`dream/llm.py` builds the chat model via `init_chat_model` with `.with_retry()` +
`.with_fallbacks()` over `DREAM_MODEL_FALLBACKS`. OpenAI-compatible gateways (e.g. DeepSeek)
work via `DREAM_LLM_BASE_URL`/`DREAM_LLM_API_KEY`. Compaction is a pre-model hook
(`agents/_shared.py`) trimming sent history to `DREAM_COMPACTION_TOKENS` via `llm_input_messages`.

## Coding Guidelines

Behavioral guidelines to reduce common LLM coding mistakes. These bias toward caution over
speed; use judgment for trivial tasks.

### 1. Think Before Coding

Don't assume. Don't hide confusion. Surface tradeoffs.

- State assumptions explicitly; if uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop and ask

### 2. Simplicity First

Minimum code that solves the problem. Nothing speculative.

- No features beyond what was asked, no unrequested abstractions/flexibility.
- No error handling for impossible scenarios.
- If the code is noticeably longer than the problem requires, rewrite it simpler.

### 3. Surgical Changes

Touch only what you must. This matters especially here:

- Don't "improve" adjacent code, especially inside `dream/prompts/` — the strict role
  separation across planner/worker/goals/retester is load-bearing; don't casually shorten it.
- Don't refactor working storage mixins (`dream/storage/`) or tool-layer scope checks
  (`web.py`'s `http_request`) without an explicit request — these are safety-critical.
- Match existing style. Remove only imports/vars your own change made unused.
- Every changed line should trace directly to the user's request.

### 4. Goal-Driven Execution

Define success criteria, loop until verified. Since there is **no automated test suite**:

- "Add validation" → trace through each invalid-input path in the code and confirm it's
  rejected; point out any path you're not fully sure about.
- "Fix the bug" → describe how to reproduce it manually, fix, then re-verify manually.
- "Refactor X" → confirm, by reading the code, that behavior is unchanged before and after;
  flag anything you couldn't fully verify this way.
- Any change touching scope enforcement → manually confirm an out-of-scope host is still
  refused by `http_request`.
- For multi-step tasks, state a brief plan:
  ```
  1. [Step] → verify: [check]
  2. [Step] → verify: [check]
  ```

---

**These guidelines are working if:** fewer unnecessary diffs, fewer rewrites from overcomplication, and clarifying questions come before implementation rather than after mistakes.
