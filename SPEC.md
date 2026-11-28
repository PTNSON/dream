# Spec: Web Attack Surface Management (Web ASM) Refactor — V1

> In-place refactor of `dream#4`. Replace the ScopeWeaver-era **Asset Graph** and
> **Coverage Graph** with a reNgine-inspired **Web ASM** module, wired closed-loop into the
> existing Engine, Exploitation Graph, and UI. **No greenfield rewrite** — keep Docker,
> FastAPI, Postgres, proxy, traffic, engine, and the planner/worker/reporter/coldcompactor
> agents intact.

## Objective

**Who/what:** An authorized web-app penetration-testing system driven by AI agents, run
experimentally against OWASP Juice Shop. Today it models a generic host/asset hierarchy
(root_domain → subdomain → service → endpoint) with a company-ownership scope and a task
**Coverage Graph**. That model carries ScopeWeaver naming and a breadth-first "asset coverage"
framing that no longer fits a single-web-app pentest.

**Goal:** Refactor the asset/coverage subsystem into a **Web Attack Surface Management** model
focused on one web application's surface (endpoints, API/JS routes, tech stack, headers/TLS,
auth surface, input params, exposed files like `/ftp`, `/metrics`, `/swagger`, `/.env`), and
close the loop:

```
Task start → ASM pre-scan → asm_exposures (untested)
          → Orchestrator reads top exposures by score → Exploitation Graph branches
          → Worker exploits → findings linked to exposure; exposure → tested/exploited
          → Worker discovers new endpoint → register_surface_exposure → back to untested
```

**Success looks like:** a task against Juice Shop pre-scans the surface, the planner opens
exploit branches from the highest-scored exposures, findings link back to their exposure, the
**Attack Surface (ASM)** UI shows live KPIs + a filterable exposure table + snapshot diff, and
no "Assets"/"Coverage Graph"/Weaver naming remains. Build and tests stay green after every step.

## Tech Stack

- **Backend:** Python 3, FastAPI (`backend/api/`), LangGraph react-agents (`backend/dream/agents/`),
  asyncpg + PostgreSQL (`backend/schema.sql` is the idempotent DDL — "restart = migrate"),
  `Store` facade assembled from per-concern mixins (`backend/dream/storage/`). `PyYAML` already
  a dependency (used for scan profiles). mitmproxy recording proxy.
- **Frontend:** Next.js 15 (App Router, `-p 8386`), React 19, TypeScript 5.7, Tailwind 3,
  `@xyflow/react` (graph), `@tanstack/react-table`, `echarts`/`recharts`, Radix UI,
  `@phosphor-icons/react` + `lucide-react`.
- **Infra:** `docker-compose.yml` (db + juice + dream), unchanged.

## Commands

```bash
# Backend DB migration = restart against schema.sql (idempotent)
docker compose up -d db juice
docker compose build dream

# Run a task (pre-scan runs automatically on task start)
docker compose run --rm dream python -m dream.main --goal "<objective>" --desc "<scope/notes>"

# Backend tests (unittest against an isolated Postgres schema; no provider calls)
cd backend && python -m pytest tests/           # or: python -m unittest discover tests

# Frontend  (node_modules is NOT committed — install once first)
cd frontend && npm install
cd frontend && npm run build                     # Next build type-checks → this IS the gate
cd frontend && npm run dev                       # http://localhost:8386
```

> **Verify-after-every-step harness:**
> - Backend: `python -m pytest backend/tests` (unittest vs. isolated Postgres).
> - Frontend: `npm run build` (Next's production build runs the TS type-check). The
>   `frontend/tests/*.test.ts` files are authored in `node:test` style but are **not runnable
>   as-is** — Node can't resolve their extensionless `.ts` imports and no loader (tsx/ts-node) is
>   installed. Making them run would mean adding a dependency (ask-first) or rewriting every
>   test's imports; out of scope for V1. New `lib/asm.ts` logic is covered by the build
>   type-check; `asm.test.ts` is authored in the same (non-executing) style for parity.
>
> A step is "not broken" when the backend suite and `npm run build` both pass (minus tests
> deliberately deleted in that step).

## Project Structure

```
backend/
  schema.sql                     → idempotent DDL (remove asset tables, add asm_* tables here)
  dream/
    asm/                         → NEW module: profiles, scanner, scoring, drift
      __init__.py
      profiles.py                → load YAML scan profiles (Quick Web Surface, Full API & Tech Recon)
      scanner.py                 → drives existing recon skills → raw surface items
      scoring.py                 → exposure_score 0–100 + risk_factors
      prescan.py                 → orchestrates a snapshot: scan → score → persist → drift
      profiles/*.yaml            → bundled profiles
    storage/
      asm.py                     → NEW AsmMixin: asm_targets/snapshots/exposures/drifts
      exploration.py             → Exploitation Graph (kept; +CHAINS_TO edge, exposure_id link)
      scope.py source            → ScopePolicy now fed from asm_targets (see scope.py in dream/)
    scope.py                     → KEEP; from_rows now reads asm_targets scope rows
    task_manager.py              → create_task triggers ASM pre-scan instead of asset/company seed
    tools/                       → add register_surface_exposure worker tool
  api/
    asm.py                       → NEW router (replaces asset_management.py): targets CRUD,
                                   trigger scan, list/filter exposures, drifts, mark ignored
frontend/src/
  app/asm/page.tsx               → NEW (replaces app/assets/page.tsx)
  components/asm/                → NEW AsmPage (KPIs, exposure table, snapshot-diff tab)
  lib/asm.ts                     → NEW types/helpers (replaces asset-radial.ts, task-coverage.ts)
  components/tasks/              → ExplorationGraph kept + relabeled "Exploitation Graph";
                                   CoverageGraph removed
docs/
  WEB_ASM.md                     → NEW contract doc (replaces WEAVER_*.md)
```

## Code Style

Match existing conventions exactly — no new patterns.

- **Storage:** one mixin per concern, added to the `Store` bases in `storage/__init__.py`;
  raw SQL via asyncpg, DDL in `schema.sql` guarded with `IF NOT EXISTS` / `DO $$` blocks.

```python
# backend/dream/storage/asm.py — mirrors the existing mixin style
class AsmMixin:
    async def add_exposure(self, target_id: int, *, identifier: str, method: str, asset_type: str,
                           exposure_score: int, source: str = "asm_prescan") -> int:
        async with self.pool.acquire() as con:           # same pool/acquire idiom as every mixin
            return await con.fetchval(
                "INSERT INTO asm_exposures(target_id, exploration_id, identifier, method, asset_type, "
                "exposure_score, source, test_status) "
                "VALUES($1,$2,$3,$4,$5,$6,$7,'untested') "
                "ON CONFLICT (target_id, exploration_id, identifier, method) DO UPDATE "
                "SET exposure_score=EXCLUDED.exposure_score RETURNING id",
                target_id, self.exp_id, identifier, method, asset_type, exposure_score, source)
```

- **API:** `APIRouter` modules wired in `api/main.py` via `include_router`; consistent response
  envelope matching sibling routers.
- **Frontend:** server component page + client table; Tailwind utility classes; `node:test` unit
  tests for pure helpers in `lib/`.
- **Naming:** `asm_*` tables, `asm/` module, `AsmMixin`, `AsmPage`. No "asset"/"company"/
  "coverage"/"weaver"/"scopeweaver" tokens remain in code, routes, UI labels, or docs.

## Testing Strategy

- **Backend (`backend/tests/`, python unittest vs. isolated Postgres):**
  - Delete asset/company-only tests: `test_asset_roadmap.py`; prune asset/scope-coupled cases in
    `test_scope.py`, `test_proxy_scope.py`, `test_overview.py`, `test_graph_api.py`,
    `test_task_manager.py` (anything asserting the old asset hierarchy / company scope).
  - Add: `test_asm.py` (exposure CRUD, scoring bounds 0–100, drift diff, test_status
    transitions untested→queued→testing→tested/exploited, `register_surface_exposure` round-trip),
    and a scope-safety test proving `http_request` still refuses out-of-scope hosts when fed from
    `asm_targets`.
- **Frontend (`frontend/tests/`, node:test):**
  - Delete `asset-radial.test.ts`, `task-coverage.test.ts`.
  - Add `asm.test.ts` for pure helpers (KPI aggregation, risk/score formatting, snapshot diff).
- **E2E:** one manual run against Juice Shop (`docker compose run … --goal …`) confirming the
  closed loop: pre-scan populates exposures → planner opens exploit branches → a finding links
  back to its exposure and flips it to `exploited`.
- No coverage % gate exists in this repo today; keep parity (don't invent one).

## Boundaries

- **Always:**
  - Run backend + frontend tests after each step; keep both green (minus deliberately deleted tests).
  - Keep `schema.sql` idempotent and guarded; DB change = restart against schema.
  - Preserve scope safety: `http_request` must still refuse out-of-scope hosts — now sourced from
    `asm_targets`.
  - Keep Exploitation Graph DB node kinds (`intent`/`fact`/`finding`) **stable**; relabel to
    Exploitation semantics (EntryPoint→Hypothesis→ExploitStep→Pivot→Impact) only in UI + prompts;
    add `CHAINS_TO` as a new edge `rel` `chains_to` (the `ck_edge_rel` CHECK is widened idempotently in
    `schema.sql`; it is written beside `derived_from` for finding parents, so lineage is unchanged).
  - Reuse existing recon skills (`skills/web-recon`, `web-discovery`, `api-recon`) to drive the
    ASM scan — no new scanner engine.
- **Ask first:**
  - Any change to engine control-flow (planner/worker loop, deadline coordinator) beyond reading
    exposures to seed intents.
  - Touching proxy/traffic/guard internals.
  - Adding a dependency (goal: add none).
  - Dropping a table that other kept code still reads.
- **Never:**
  - Rewrite the system from scratch or replace FastAPI/Postgres/LangGraph/Docker.
  - Point scans at anything but authorized targets (Juice Shop in the lab).
  - Delete a failing test to make a step "pass" without noting it.
  - Commit secrets or real target data.

## Refactor Sequence (step-wise, build/test green after each)

Ordered so nothing references a removed thing before its replacement exists.

1. **DB schema — add ASM, keep old tables temporarily.** Add `asm_targets`, `asm_snapshots`,
   `asm_exposures`, `asm_drifts` to `schema.sql` (+ nullable `exploration_nodes.exposure_id`
   FK — findings are exploration nodes, there is no separate findings table). Do **not** drop asset tables yet. *Verify:* restart migrates clean;
   all tests pass.
2. **Storage `AsmMixin` + scoring.** Add `storage/asm.py`, register in `Store` bases. Add
   `asm/scoring.py`. *Verify:* `test_asm.py` (new) passes.
3. **ASM scan + pre-scan.** Add `asm/profiles.py`, `profiles/*.yaml`, `asm/scanner.py` (wraps
   recon skills), `asm/prescan.py` (scan→score→snapshot→drift). *Verify:* pre-scan unit test
   against a stub target populates exposures + a snapshot.
4. **Scope rewire.** Point `scope.py` `from_rows`/`ScopePolicy` at `asm_targets`; update
   `task_manager.create_task` to write target/scope into `asm_targets` and trigger the ASM
   pre-scan instead of `insert_task_companies` / `task_scope` asset seeding. *Verify:* scope-safety
   test (out-of-scope host refused) passes.
5. **API router swap.** Add `api/asm.py` (targets CRUD, trigger scan, list/filter exposures,
   drifts, mark `ignored`); replace `asset_management_router` wiring in `api/main.py`; update
   `overview.py`, `graph_reader.py`, `application_reads.py` to read ASM instead of asset coverage.
   *Verify:* `test_system_ui_api.py` / `test_overview.py` adjusted + passing.
6. **Engine/agent closed loop.** Planner (`agents/planner.py` + `engine/engine.py`) reads top
   `asm_exposures` by `exposure_score` desc (and new drifts) to seed Exploitation Graph intents
   with `exposure_id`; add `CHAINS_TO`. Worker (`agents/worker.py`): link `exposure_id` on
   findings/nodes, flip exposure `exploited`/`tested`, and add the `register_surface_exposure`
   tool writing back `source='agent_runtime'`, `test_status='untested'`. Relabel node semantics
   in prompts. *Verify:* `test_exploration.py` + new loop test pass; one Juice Shop smoke run.
7. **Frontend ASM page.** Add `lib/asm.ts`, `components/asm/`, `app/asm/page.tsx`; swap sidebar
   `Assets`→`Attack Surface (ASM)`. Delete `components/assets/`, `app/assets/`, `lib/asset-radial.ts`.
   *Verify:* `npm run build` + `asm.test.ts` pass.
8. **Frontend relabels + remove Coverage.** Sidebar/route labels: `Tasks`→`Campaigns`,
   `Guard`→`RoE Policy`, `Traffic`→`HTTP Evidence`; inside a campaign show `Exploitation Graph`
   (rename from Exploration), remove the `Coverage Graph` tab. Delete `components/tasks/coverage-graph.tsx`,
   `lib/task-coverage.ts`, `tests/task-coverage.test.ts`. *Verify:* build + tests pass.
9. **Drop old tables + dead code + docs.** Now that nothing references them: remove
   `storage/assets.py`, `storage/companies.py`, `storage/asset_blocking.py` (and their `Store`
   bases/mixins), drop `assets`/`asset_edges`/`companies`/`company_scope`/`asset_block_rules`
   from `schema.sql` (+ `migrations.py` cleanup). Delete `docs/WEAVER_AGENT_PARITY.md`,
   `docs/WEAVER_IMPLEMENTATION_REVIEW_2026-11-03.md`; add `docs/WEB_ASM.md`. Delete remaining
   asset-only backend tests (`test_asset_roadmap.py`). *Verify:* full suite green; grep finds no
   `asset`/`company`/`coverage`/`weaver` references outside historical docs.

## Success Criteria

- [ ] `schema.sql` restart migrates clean; `asm_targets/snapshots/exposures/drifts` exist;
      `assets/asset_edges/companies/company_scope/asset_block_rules` no longer created.
- [ ] A task against Juice Shop auto-runs an ASM pre-scan that writes `asm_exposures`
      (`test_status='untested'`, `source='asm_prescan'`, `exposure_score` in 0–100).
- [ ] Planner opens Exploitation Graph branches from the top-scored exposures (and new drifts);
      intents carry `exposure_id`; `CHAINS_TO` edges are usable.
- [ ] A worker finding links its `exposure_id`, increments `findings_count`, and flips the
      exposure to `exploited`; a clean branch flips it to `tested`.
- [ ] `register_surface_exposure(...)` writes a new `agent_runtime` exposure (`untested`) that the
      orchestrator then schedules.
- [ ] `http_request` still refuses out-of-scope hosts, now sourced from `asm_targets`.
- [ ] ASM UI shows the four KPIs (Exposed Endpoints, High-Risk Surfaces, Exploited/Findings
      Linked, New Drifts), a filterable exposure table (Risk Score / Tech / test_status), and a
      Snapshot Diff tab.
- [ ] Sidebar reads `Campaigns`, `Attack Surface (ASM)`, `HTTP Evidence`, `RoE Policy`; a campaign
      shows `Exploitation Graph` and has no `Coverage Graph` tab.
- [ ] Backend + frontend tests pass after every step; no `asset`/`company`/`coverage`/`weaver`
      tokens remain in code/routes/UI labels.

## Out of Scope (Deferred)

- Full reNgine toolchain (subfinder/nuclei/amass/external scanners) — V1 reuses in-repo recon skills.
- Multi-target / multi-domain org-wide ASM — V1 is scoped to one web app per campaign.
- Full schema migration of Exploitation Graph node kinds to new names — V1 relabels in UI/prompts
  only (DB kinds stay `intent/fact/finding`).
- Scheduled/recurring ASM scans and historical drift analytics beyond last-snapshot diff.
- New coverage-percentage gate or metric to replace the removed Coverage Graph.

## Resolved Decisions (were Open Questions — approved 2026-11-28)

1. **`asm_exposures` dedup key** — RESOLVED: use the proposed default and keep it tunable later.
   Dedup key `(target_id, exploration_id, identifier, method)` — `UNIQUE NULLS NOT DISTINCT`, so
   manual scans with no campaign (`exploration_id` NULL) dedup too — where `identifier` = **normalized URL**:
   lowercase scheme+host, default port stripped, path kept verbatim, trailing slash trimmed
   (except root), query reduced to its **sorted set of param names** (values dropped). This is what
   lets a runtime-discovered endpoint merge (`ON CONFLICT … DO UPDATE`) with its pre-scan twin.
   Normalizer lives in `asm/scoring.py` (or a small `asm/identity.py`) and is unit-tested.
2. **Scoring formula** — RESOLVED: use the proposed default, documented in `docs/WEB_ASM.md`, easy
   to retune. `exposure_score` = clamp(0–100) of a weighted sum:
   `auth_required` (unauth-reachable +30), `asset_type` weight (exposed file / `.env` / `.git` /
   backup = 40, swagger/openapi/actuator/metrics = 30, api route = 20, auth surface = 20, html
   endpoint = 10, JS-bundle route = 10, static JS/CSS = 5), sensitive-path keyword hit (+15), input-param count (+2 each, cap +10). `risk_factors`
   stores the itemized contributors. Unit-tested for bounds + ordering.
3. **Frontend verify gate** — RESOLVED: ignore the stale "no test suite" note. Gate = `npm run build`
   (Next's build type-checks). Empirically confirmed `node --test` does **not** run the existing
   `.ts` tests (extensionless-import resolution fails; no tsx/ts-node installed; `node_modules` not
   committed). No test runner will be added (dependency = ask-first). See the Testing Strategy note.
4. **`task_scope` other readers** — RESOLVED: before the scope rewire (step 4), `grep -rn task_scope`
   across the whole repo; every reader must be repointed at `asm_targets` scope or confirmed dead
   before `task_scope` is dropped in step 9. Treated as an explicit substep, not an assumption.
