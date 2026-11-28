# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

**Dream** is an AI-agent penetration-testing system for *authorized* web-application targets
(lab target: OWASP Juice Shop). Python/LangGraph planner–worker engine + FastAPI + PostgreSQL
backend (`backend/`), Next.js dashboard (`frontend/`). A campaign (API/UI name for a "task" /
`exploration`) maps its target's **web attack surface (Web ASM)**, then agents exploit the
riskiest exposures on an **Exploitation Graph**. Current design: `SPEC.md`, `docs/WEB_ASM.md`;
refactor history: `tasks/plan.md`, `tasks/todo.md`.

> Targets must be ones the operator is authorized to test. Scope is enforced in code at the HTTP
> tool layer, not just in prompts — never weaken it (see "Scope" below).

## Commands

```bash
# Full stack (db + api :8000 + web :8386), from this directory
docker compose up -d --wait
docker compose logs --tail=100 api web

# One CLI task run (compose profile "cli"; needs a model + provider key in .env)
docker compose run --rm dream python -m dream.main --goal "<objective>" --desc "<target URL + scope>"
#   also: --resume <task>, --retest <finding_id> --task <task>, --report <task> --format md|json [--out f]
```

Docker runs inside WSL on the dev machine (`wsl docker ...`). This directory's compose project
name defaults to `dream`, which collides with sibling checkouts' running stacks — use
`-p <unique-name>` for any throwaway stack.

**Backend tests** — `unittest`, run from `backend/`. DB tests are skipped silently unless
`DREAM_TEST_PG_DSN` points at a dedicated Postgres (each test creates/drops its own schema).
Tests import each other by bare module name, so `tests/` must be on `PYTHONPATH`:

```bash
cd backend
DREAM_TEST_PG_DSN=postgresql://u:p@host:5432/db DREAM_MODEL=invalid:no-provider DREAM_PROXY=0 \
  PYTHONPATH=tests python -m unittest discover -s tests -v                 # full suite (~17 min)
PYTHONPATH=tests python -m unittest -v test_asm_scope                      # one module
PYTHONPATH=tests python -m unittest test_asm.AsmStoreTests.test_status_rules_protect_findings_and_operator_ignore
```

The image `dream-backend:local` has all Python deps; mounting `backend/` over `/app` runs the
working tree without rebuilding. The compose `verify-db` keeps data on a 256 MB tmpfs — too small
for the full suite (Postgres crashes mid-run); use a normal-disk Postgres. ~15 tests fail in any
environment without the (absent) `runfrontend.sh` launcher, a browser stack, or under load
(launcher, browser-runtime, deadline/retest timing) — compare failures against a baseline run
rather than expecting a clean pass.

**Frontend** — no lint/test script. The gate is the production build, which type-checks
everything under `tsconfig` `include` (including `frontend/tests/*.ts`):

```bash
cd frontend && npm ci && npm run build      # dev: npm run dev (port 8386)
```

`frontend/tests/*.test.ts` use `node:test` but do **not** execute as-is (extensionless `.ts`
imports, no TS loader installed); treat them as type-checked specs. The checkout path contains
`#`, which webpack mishandles — build in a container (copy the tree, `npm ci && npm run build`
on `node:22-bookworm-slim`, the image `frontend/Dockerfile` uses) if a local build misbehaves.

README references `run.md`, `runfrontend.sh`/`.bat` and `.env.example`; they are not present in
this checkout.

## Architecture

**Two layers that must not be confused.** `dream/engine/engine.py` is a plain asyncio
orchestrator, not a LangGraph graph: one planner loop (wakes on graph changes or a heartbeat,
debounced) plus N worker loops that atomically claim one open intent each
(`UPDATE … FOR UPDATE SKIP LOCKED` in `storage/exploration.py::claim_next`), a deadline
coordinator, and a stop condition (last goal proven or frontier empty). The agents in
`dream/agents/` (goals, planner, worker, reporter, retester, mainagent, coldcompactor) are each a
LangGraph react agent. Run flow (`main.py::execute_task`): goals agent decomposes the objective
and registers scope → **ASM pre-scan** → engine.

**Storage.** `schema.sql` is idempotent and re-run on every start ("restart = migrate"): all DDL
must be `IF NOT EXISTS` / guarded `DO $$` blocks, and constraint changes need an explicit
drop/re-add for existing DBs (e.g. `ck_edge_rel`, which lists the allowed edge relations). `Store`
(`storage/__init__.py`) is a facade of per-concern mixins, scoped to one campaign (`exp_id`); add a
concern as a new mixin. Method-resolution order matters when two mixins define the same name.

**Exploitation Graph** (`exploration_nodes` / `exploration_edges`): node kinds stay
`begin/goal/intent/fact/finding/hint/digest`; the EntryPoint → Hypothesis/ExploitStep → Pivot →
Impact vocabulary exists only in prompts and the UI. An intent with `exposure_id` is an
EntryPoint; an intent whose parent is a finding also gets a `chains_to` edge. Settled nodes fold
into `digest` nodes (`storage/coldgraph.py`) to keep planner context small.

**Web ASM** (`dream/asm/`, `storage/asm.py`, `api/asm.py`; contract in `docs/WEB_ASM.md`):
`asm_targets` (origin + `scope_rules`), `asm_snapshots`, `asm_exposures` (scored surface; unique
`NULLS NOT DISTINCT (target_id, exploration_id, identifier, method)`), `asm_drifts`. All exposure
writes go through `AsmMixin.add_exposure`, which normalizes the identifier and re-scores
(`asm/scoring.py`) and merges re-observations. Exposure status moves with the loop:
`add_intent(exposure_id)` → queued, claim → testing, `report_finding` → exploited (same
transaction), intent done/exhausted → tested, blocked/stopped → untested; progress states never
overwrite `exploited` or operator `ignored`. The planner sees `graph_overview()["attack_surface"]`
each round; workers add surface with `register_surface_exposure`. Recon V2 (`SPEC-asm-recon-v2.md`): OpenAPI
expansion, passive header `hygiene`, scanner `signals` (nuclei/dalfox/crlfuzz, always through a
short-lived scoped proxy, bundled templates only — candidates, never findings) and periodic scans
(`asm/schedule.py`, API lifespan loop).

**Scope** (`dream/scope.py`, `storage/asm.py`): `Store.scope_policy()` is the single source for
every HTTP path — the `WebRequest` tool (`tools/web.py::_scoped_do`, re-checked on every redirect
hop + Host-header match), the mitmproxy recording proxy (`proxy.py`), the browser runtime, and the
ASM scanner (which reuses the `skills/api-recon` parsers but never runs their raw-`urllib`
scripts). Rules come from the campaign's target; no target or a revoked target (`[]`) refuses
everything. An agent may only extend a target no other campaign uses. Any change here must keep
`backend/tests/test_asm_scope.py` passing.

**Shell guard** (`dream/guard.py`): `run_command` passes a denylist then a mode (`approve` default,
`deny`, `allow` for isolated labs). It is a gate, not a sandbox.

**Prompts** (`dream/prompts/`) are load-bearing — the strict planner/worker/goals separation is the
main quality lever; edit surgically, never shorten. They are seeded into a DB prompt registry
(`registry.py`) and the planner body goes through `.format(goal=...)`, so literal braces must be
`{{ }}`. New code tools are auto-bound to their agent role; tools allowed after a run's budget
expires are listed in `execution.py::_SAVE_TOOLS`.

**API ↔ UI.** Every `/api/*` router requires `Authorization: Bearer $DREAM_API_TOKEN` (503 if
unset). The Next.js server proxies browser calls through **allowlists** —
`frontend/src/lib/server/system-proxy.ts` (paths per method + forwarded query keys) and
`frontend/src/lib/server/task-proxy.ts`; a new backend route or query parameter is unreachable from
the UI until added there. Backend reads return bigint IDs as strings; proxy responses are always
parsed as JSON (don't return 204 from routes the UI calls). UI names (keep them): Tasks (`/tasks`),
Attack Surface (`/asm`), Traffic (`/traffic`), Guard (`/guard`); browser tab title `Dream`.

Config is env-driven (`dream/config.py`): `DREAM_MODEL`/`DREAM_MODEL_FALLBACKS`,
`DREAM_LLM_BASE_URL`/`DREAM_LLM_API_KEY` (OpenAI-compatible gateways), `DREAM_WORKERS`,
`DREAM_CMD_MODE`, `DREAM_PROXY`, `DREAM_EVIDENCE`, `DREAM_PG_DSN`, `DREAM_API_TOKEN`.
