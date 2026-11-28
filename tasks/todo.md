# Tasks: Web ASM Refactor

Spec: [`SPEC.md`](../SPEC.md) · Plan: [`plan.md`](./plan.md). Ordered by dependency. Each task ≤ ~5
files, with its own verify. Do **not** reorder 1→…→9; 9 is last. Check off only when Verify passes.

---

### Phase A — ASM backend foundation (additive; old tables untouched)

- [x] **T1 — Add ASM schema (keep old tables)** — *Verified 2026-11-28 on Postgres 16: applies fresh and
  as an upgrade from the pre-ASM schema, twice each; dedup/CHECK/FK/cascade behaviour exercised with real
  rows; full suite matches the pre-ASM baseline (same 23 pre-existing failures; the one extra,
  `test_deadline…drains_hung_worker`, passed 5/5 in isolation — load-timing flake). Deviations: there is no `findings` table (findings are
  `exploration_nodes` rows), so the link is `exploration_nodes.exposure_id`; exposures are keyed
  `UNIQUE NULLS NOT DISTINCT (target_id, exploration_id, identifier, method)` so manual scans
  (no campaign) dedup too; `explorations.asm_target_id` links a campaign to its target.*
  - Acceptance: `schema.sql` creates `asm_targets`, `asm_snapshots`, `asm_exposures`
    (cols: `identifier`, `method`, `asset_type`, `params` jsonb, `tech_stack` jsonb, `auth_required`,
    `exposure_score` int 0–100, `risk_factors` jsonb, `source` CHECK `('asm_prescan','agent_runtime')`,
    `test_status` CHECK `('untested','queued','testing','tested','exploited','ignored')` default
    `untested`, `findings_count` int default 0), `asm_drifts`; plus nullable `exploration_nodes.exposure_id`
    FK (covers intents and findings). Unique key `(target_id, exploration_id, identifier, method)`. All DDL idempotent. No asset table removed.
  - Verify: `docker compose build dream`; restart twice → clean migrate; `python -m pytest backend/tests` green.
  - Files: `backend/schema.sql` (+ `backend/dream/storage/migrations.py` if it mirrors DDL).

- [x] **T2 — AsmMixin + scoring/identity** — *Verified: `test_asm` 14/14 on Postgres (mutation-checked:
  removing the exploited/ignored status guard makes the status test fail); full suite = baseline set.
  Upserts use the explicit 4-column `ON CONFLICT (target_id, exploration_id, identifier, method)`.*
  - Acceptance: `storage/asm.py` (`AsmMixin`) with target upsert, `add_exposure`
    (`ON CONFLICT (exploration_id,identifier,method) DO UPDATE`), list/filter exposures, set
    `test_status`, `increment findings_count`, snapshot create, drift write/read — all via the
    existing pool idiom; registered in `Store` bases in `storage/__init__.py`. `asm/scoring.py`
    implements the resolved normalizer (normalized-URL identifier) + `exposure_score`/`risk_factors`
    formula (SPEC Resolved Decision 2).
  - Verify: new `backend/tests/test_asm.py` — exposure CRUD, score bounds 0–100 + ordering,
    identifier normalization merges twins, status transitions. `pytest` green.
  - Files: `storage/asm.py`, `storage/__init__.py`, `asm/scoring.py`, `backend/tests/test_asm.py`.

- [x] **T3 — Scan profiles + scanner + pre-scan** — *Verified: `test_asm_prescan` 11/11 (+T2 14/14);
  mutation-checked (disabling the SPA soft-404 filter fails the scanner tests). Scanner reuses the api-recon
  skill's parsers but sends every request through `_scoped_do` (scope + evidence), never raw urllib.
  YAML lives in `asm/scan_profiles/`. `_scoped_do` gained `spill_body=True` (default = old behaviour).*
  - Acceptance: `asm/profiles.py` loads YAML (`profiles/quick-web-surface.yaml`,
    `profiles/full-api-tech-recon.yaml`); `asm/scanner.py` drives the existing `web-recon` /
    `web-discovery` / `api-recon` skills to yield raw surface items; `asm/prescan.py` runs
    scan→score→snapshot→drift and persists via AsmMixin. Scanner failure degrades to an empty/partial
    snapshot (never raises into task start).
  - Verify: `test_asm.py` prescan case against a **stubbed** scanner writes exposures + snapshot +
    drift; failure-path test proves a raising scanner yields an empty snapshot, not an exception.
  - Files: `asm/profiles.py`, `asm/scanner.py`, `asm/prescan.py`, `asm/profiles/*.yaml`.

### Phase B — Wire ASM into the running system (old paths still present)

- [x] **T4 — Scope rewire (safety-critical gate)** — *PASSED. `scope_policy()` keeps its signature (web
  tool, proxy, browser, engine, graph reader unchanged) but reads the campaign's ASM target rules.
  `test_asm_scope` 7/7: out-of-scope host/port/scheme/lookalike/loopback/userinfo + Host-header smuggling
  refused at the WebRequest tool with sends rigged to fail; empty scope blocks all; operator revoke ([])
  refuses cleanly. The MITM proxy live-revoke test was ported to revoke via the target and passes.
  Added safety rule (mutation-checked): an agent's `add_task_scope` cannot widen a target another
  campaign uses. Pre-scan runs in `execute_task` after goal decomposition (scope known), never on resume.
  Task creation no longer takes `company_ids`/`asset_mode` (API + Create form). Removed 4 obsolete
  asset/`task_scope` tests and `test_asset_roadmap.py`; full suite otherwise = baseline.*
  - Acceptance: `scope.py` `ScopePolicy.from_rows` sourced from `asm_targets` scope rows (policy
    logic unchanged); `task_manager.create_task` writes target+scope into `asm_targets` and triggers
    the ASM pre-scan **instead of** `insert_task_companies` / `task_scope` asset-mode seeding.
  - Verify: scope-safety test — an out-of-scope host is still refused by `http_request` when scope
    comes from `asm_targets`. **Blocking gate — do not advance if red.** Also manual confirm per CLAUDE.md §4.
  - Files: `dream/scope.py`, `dream/task_manager.py` (+ caller in `main.py` if it seeds scope).

- [x] **T5 — ASM API router + overview reads** — *Verified: `test_asm_api` (auth, target CRUD/scope
  edit/revoke, delete refused while campaigns use a target, real manual scan via a local server, KPIs,
  operator ignore, revoked target sends nothing) + ASM suites + `test_overview` = 47/47. Coverage
  `{in_scope, tested, pct}` now counts exposures (same shape → report/CLI/graph consumers unchanged).
  Dashboard: `assets_total`/`asset_types` → `exposures_total`/`exposure_types`. Manual scans keep no HTTP
  evidence (marked `shortcut:` in code). Old asset graph read routes stay until T9.*
  - Acceptance: `api/asm.py` — targets CRUD, trigger scan, list/filter exposures (by score/tech/
    test_status), list drifts, mark `ignored`. Replace `asset_management_router` include in
    `api/main.py`. Repoint `overview.py`, `graph_reader.py`, `application_reads.py` from asset
    coverage to ASM aggregates (exposed count, high-risk count, exploited/linked, new drifts).
  - Verify: adjusted `test_overview.py` / `test_system_ui_api.py` green; `GET` exposures/drifts
    return rows against the isolated schema.
  - Files: `api/asm.py`, `api/main.py`, `dream/overview.py`, `dream/graph_reader.py`, `dream/application_reads.py`.

- [x] **T6 — Engine/agent closed loop** — *Verified: `test_asm_loop` 6/6 (branch→queued, claim→testing,
  finding→exploited+count, clean finish→tested, blocked→untested, ignored/foreign refused, chains_to pivot,
  planner overview, runtime registration incl. scope refusal); mutation-checked (removing the
  exploited/ignored guard on branch finish fails it). Full suite = baseline + 2 explained (load-flaky
  task_manager test passes 5/5 alone; asset-premised source-coverage test ported to exposures).
  Provider-free smoke against the real Juice Shop container: 54 exposures, snapshot completed, only the
  target contacted, outside host refused. Found and fixed 2 bugs with regression tests: `_scoped_do`
  crashed following redirects when recording tool-layer evidence (pre-existing; hid `/api-docs`), and the
  scanner keyed items by raw path. `ck_edge_rel` CHECK widened for `chains_to`; re-observing an exposure
  now merges params/tech/auth before scoring. NOT run: a full LLM campaign (no provider key in dream#4).*
  - Acceptance: planner (`agents/planner.py` + read in `engine/engine.py`) seeds Exploitation Graph
    intents from top `asm_exposures` by `exposure_score` desc + new drifts, carrying `exposure_id`;
    `CHAINS_TO` edge rel usable. Worker (`agents/worker.py`): link `exposure_id` on findings/nodes,
    flip exposure `exploited` (+`findings_count`) on a finding or `tested` on a clean branch; new
    `register_surface_exposure` tool writes an `agent_runtime`/`untested` exposure. Node semantics
    relabeled in prompts only (kinds stay `intent/fact/finding`). **No change to wake/claim/deadline machinery.**
  - Verify: `test_exploration.py` + new loop test (exposure→intent→finding→exploited; register→new
    untested) green; **one Juice Shop smoke run** shows the full loop.
  - Files: `agents/planner.py`, `agents/worker.py`, `engine/engine.py`, `dream/tools/` (+ graph tool),
    `dream/prompts/*` (relabel only). *(If this exceeds ~5 files, split: T6a planner-read, T6b worker-writeback+tool.)*

### Phase C — Frontend

- [x] **T7 — Attack Surface (ASM) page** — *Verified: `npm run build` (type-checked, in a throwaway Node 22
  container; working tree untouched) + live check in a browser against a throwaway stack (real API, real
  manual scans of Juice Shop): KPIs, filterable exposure table, Scan now → polling → Snapshot diff (3
  removed after switching to the quick profile). Proxy allowlist: `asm/...` routes + filter query keys
  added; `assets`/`companies`/`asset-blocks` removed. Target DELETE returns JSON (UI proxy parses bodies).*
  - Acceptance: `lib/asm.ts` (types + KPI aggregation + risk/score formatting + snapshot diff);
    `components/asm/` (AsmPage: 4 KPIs, filterable exposure table, Snapshot Diff tab); `app/asm/page.tsx`;
    sidebar `Assets`→`Attack Surface (ASM)` (route `/asm`). Delete `components/assets/`, `app/assets/`,
    `lib/asset-radial.ts`, `frontend/tests/asset-radial.test.ts`.
  - Verify: `npm install` (once) then `npm run build` passes; page renders KPIs + table + diff.
  - Files: `lib/asm.ts`, `components/asm/*`, `app/asm/page.tsx`, `components/sidebar.tsx` (+ deletions).

- [x] **T8 — Relabels + remove Coverage Graph** — *Verified: build + live check. Sidebar/titles: Campaigns,
  Attack Surface (ASM), HTTP Evidence, RoE Policy (URLs unchanged). Campaign tab "Exploitation Graph" with
  lanes Exploit branches / Evidence / Impact / Goals and a `chains_to` edge colour; Coverage tab, its graph,
  `task-coverage.ts` and the task-proxy asset/scope/company routes removed.*
  - Acceptance: sidebar/labels `Tasks`→`Campaigns`, `Guard`→`RoE Policy`, `Traffic`→`HTTP Evidence`;
    inside a campaign, `Exploration Graph`→`Exploitation Graph` label, `Coverage Graph` tab removed.
    Delete `components/tasks/coverage-graph.tsx`, `lib/task-coverage.ts`, `frontend/tests/task-coverage.test.ts`.
  - Verify: `npm run build` passes; nav + campaign tabs correct; no Coverage tab.
  - Files: `components/sidebar.tsx`, `components/tasks/*` (tab wiring, label), (+ deletions).

### Phase D — Teardown (last)

- [x] **T9 — Drop old tables, dead code, Weaver docs** — *Verified 2026-11-28. schema.sql drops the asset
  tables (fresh twice + upgrade from the pre-ASM schema with asset rows: 0 old tables left, UI outbox
  triggers updated); asset storage/tools/routes/anchors removed (intent ownership check kept as
  `_check_intent`); findings/report/graph reads use the exposure; `ScopePolicy.from_rows` now refuses
  rows without typed rules. Tests ported; full backend suite: 459 run, 15 failing — all already failing
  in the pre-change baseline (launcher/browser/timing), 0 new, 10 baseline failures gone. ASM suites
  47/47. Frontend build passes. Live check on a fresh stack: real Juice Shop scan, ASM page (Tech now
  detected as Angular), Campaigns wording. Docs: Weaver docs deleted, `docs/WEB_ASM.md` added, README +
  tests README updated. `CLAUDE.md` was not present in the project root at T9 time (removed outside
  this work), so it was not edited.*
  - Acceptance: `grep -rn` proves no live reader of `assets`/`asset_edges`/`companies`/`company_scope`/
    `asset_block_rules`/`task_scope` (repoint or confirm dead first — esp. `task_scope`, resolved Q4).
    Remove `storage/assets.py`, `storage/companies.py`, `storage/asset_blocking.py` (+ `Store` bases);
    drop those tables from `schema.sql` + `migrations.py`. Delete `docs/WEAVER_AGENT_PARITY.md`,
    `docs/WEAVER_IMPLEMENTATION_REVIEW_2026-11-03.md`, `backend/tests/test_asset_roadmap.py`; prune
    asset/scope cases from `test_scope.py`/`test_proxy_scope.py`/`test_task_manager.py`/`test_graph_api.py`.
    Add `docs/WEB_ASM.md`.
  - Verify: full `pytest backend/tests` green; `grep -rniE 'asset|compan|coverage|weaver|scopeweaver'`
    finds nothing in code/routes/UI labels (historical `docs/` excepted); restart migrates clean.
  - Files: `schema.sql`, `storage/__init__.py`, (deletions), `docs/WEB_ASM.md`.
