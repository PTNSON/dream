# Web Attack Surface Management (Web ASM)

Replaces the ScopeWeaver-era asset graph (companies, assets, anchors, `task_scope`, asset blocks).
A campaign (task) attacks one web application. Its **target** defines the authorized scope; a
**pre-scan** maps the target's surface into scored **exposures**; the planner opens exploit
branches on the riskiest exposures; worker results flow back into each exposure's status.
Spec: [`SPEC.md`](../SPEC.md) · tasks: [`tasks/todo.md`](../tasks/todo.md).

## Data model (`backend/schema.sql`)

| Table | Holds |
|---|---|
| `asm_targets` | One web app: `base_url` (canonical origin, unique), `scope_rules` (`[{kind, value}]`, ScopeRule format), scan `profile` |
| `asm_snapshots` | One scan: target, campaign (`exploration_id`, NULL = manual scan), status `running/completed/partial/failed`, the `surface` it saw, errors |
| `asm_exposures` | Scored surface item: `identifier` + `method`, `asset_type`, `params`, `tech_stack`, `auth_required`, `exposure_score` 0–100, `risk_factors`, `source` (`asm_prescan`/`agent_runtime`), `test_status`, `findings_count`. Unique `NULLS NOT DISTINCT (target_id, exploration_id, identifier, method)` |
| `asm_drifts` | Diff of a snapshot against the target's previous usable one: `added` / `removed` / `changed` (score moved) |

Links: `explorations.asm_target_id` (campaign → target) and `exploration_nodes.exposure_id`
(intent/fact/finding → exposure). Upgrading drops the old asset tables (restart = migrate).

## Scope and safety

- `Store.scope_policy()` keeps its signature; every HTTP path (WebRequest tool, recording proxy,
  browser, engine, ASM scanner) still calls it per request. It now returns the rules of the
  campaign's target (plus source tasks' targets). No linked target, or a revoked target
  (`scope_rules = []`), means **refuse everything** — never an error, never a fallback.
- `add_task_scope` (goals agent, CLI fallback) creates or links the target from the first URL/host
  rule. An agent may extend a target only if **no other campaign uses it**; a shared target's scope
  is changed by the operator in the ASM page/API. A CIDR cannot create a target.
- The scanner never runs the recon skill scripts as processes (their raw `urllib` would bypass the
  scope gate). It imports their pure parsers and sends every request through `_scoped_do`, which
  re-checks scope on each redirect hop and records evidence.
- A row without typed rules is rejected by `ScopePolicy.from_rows` (the legacy asset-row fallback
  was removed).

## Scan (`backend/dream/asm/`)

`prescan.run_prescan` = start snapshot → `scanner.scan_surface` → `add_exposure` per item →
finish snapshot → record drifts. It never raises into campaign start; failures land on the
snapshot. A failed scan records no drift (it would otherwise report the whole surface removed).

The scanner fetches the entry page, fingerprints the SPA fallback page with a random path (a
single-page app answers every unknown path 200 + `index.html`; matching probes are discarded),
mines same-origin JS bundles with the `api-recon` skill's `extract_endpoints` / `extract_routes`
/ `chunk_urls`, probes the profile's well-known paths, and (full profile) GETs each discovered
route to learn status/auth. Items are keyed by normalized identifier, so `/x` and `/x/` merge and
the first classification wins. URLs are built by concatenating onto the target origin — a JS
string like `host:8080/x` can never move an exposure to another host.

Profiles (YAML, `asm/scan_profiles/`): `quick-web-surface` (default; runs at campaign start)
and `full-api-tech-recon` (more bundles/probes, probes discovered routes, light vuln scan).

**OpenAPI** (`asm/openapi.py`, profile `openapi: true`): each found `api_doc` is read as a spec
(the URL itself, `/swagger.json`, `/openapi.json`, or the `swaggerDoc` embedded in
`/swagger-ui-init.js` — Juice Shop's form). Every (path, method) becomes an exposure with its
path/query/body parameter names; `auth_required` is true when security applies, else unknown. A
`servers`/`basePath` on another origin keeps only its path: operations are rebased onto the
target, never followed. Items are keyed by (identifier, method).

**Passive header analysis** (`asm/headers.py`, no extra requests) on every fetched response:
`missing_csp`, `missing_xfo` (HTML), `missing_hsts` (https), cookie flags (`HttpOnly`, `Secure`
on https, `SameSite`), `cors_wildcard`, `cors_reflect_credentials` (a foreign origin allowed with
credentials), `verbose_error` (stack trace on 5xx). WAF/CDN fingerprints from headers/cookies go
into `tech_stack` as `WAF:<name>`. Stored as `hygiene` on the exposure.

**Light vulnerability scan** (`asm/vulnscan.py`, profile `vuln_scan:` — full profile only):
`nuclei`, `dalfox`, `crlfuzz` (already in the backend image; a missing binary is a skip). Every
tool gets Dream's **scoped recording proxy** via its proxy flag and the proxy env vars; the proxy
refuses out-of-scope requests, and with no proxy (`DREAM_PROXY=0`) the step is skipped. Manual
and scheduled scans start a short-lived proxy for the step (one at a time per process); campaign
pre-scans start theirs before the engine's own proxy. Inputs: the `top_n` riskiest exposures;
dalfox only on GET exposures with parameters; crlfuzz on the root. `rate_limit` and a wall-clock
`budget_seconds` (default 240 s; tools are killed at expiry, the snapshot becomes `partial`).
Nuclei runs only the templates in `asm/nuclei_templates/` (`root/` against the origin, `dast/`
fuzzing parameters) with `-duc -ni`: no template download, no interactsh. Hits outside the
target origin are dropped. Results are **unconfirmed candidates** stored as `signals`
`[{tool,id,name,severity,matched_url}]`, never findings; a hit on unseen in-origin surface creates
its exposure. On Juice Shop the bundled set flags `/ftp`, `/encryptionkeys`, `/support/logs`
listings, `/metrics`, the Swagger UI and an SQL error in `/rest/products/search?q=`.

**Periodic scans** (`asm/schedule.py`): `asm_targets.scan_interval_minutes` (30–10080, NULL = off)
and `next_scan_at`. An API-lifespan loop wakes every 60 s and claims due targets with one
`UPDATE … RETURNING` (`FOR UPDATE SKIP LOCKED`), so concurrent API processes never double-scan,
then starts the same manual scan as `POST /scans`. A failed scan keeps its schedule.

## Identity and score (`asm/scoring.py`)

`identifier` = normalized URL: scheme/host lowercased, default port dropped, path kept verbatim
(case-sensitive), trailing slash trimmed except root, query reduced to its sorted parameter
**names**, fragment dropped. Re-observing an exposure **merges** params/tech and keeps a known
`auth_required` unless the new observation states one, then re-scores the merged view; it never
resets `test_status`, `findings_count` or `source`.

`exposure_score` = min(100, sum of): asset type (exposed file 40, API doc 30, API route 20, auth
surface 20, endpoint 10, JS route 10, static asset 5) + unauthenticated 30 + sensitive path word
15 + 2 per input parameter (max 10) + header hygiene (5 each; cookie flags max 10;
`cors_reflect_credentials` 20, `verbose_error` 10; hygiene total max 20) + scanner signals
(critical/high 25, medium 15, low/info 5; max 30). `risk_factors` lists each contribution
(`signal:<tool>:<id>:<severity>` for candidates — the planner prompt tells agents to verify those
first). Defaults; retune here.

## Closed loop (planner ⇄ worker)

| Event | Exposure |
|---|---|
| Planner `add_intent(..., exposure_id)` (EntryPoint) | `untested → queued`; intent payload gets the exposure (URL, method, params, auth) |
| Worker claims the intent | `testing` |
| `report_finding` on that intent (same transaction) | `exploited`, `findings_count + 1`; finding gets `exposure_id` |
| Branch ends `done` / `exhausted` | `tested` |
| Branch ends `blocked` / `stopped` | back to `untested` (eligible again) |
| Worker `register_surface_exposure(url, …)` | new `agent_runtime` exposure, `untested`, scope-checked, auto-scored |
| Operator ignore / restore | `ignored` / `untested` |

Progress states never overwrite `exploited` or `ignored`. The planner's per-round
`graph_overview` carries `attack_surface` (status counts, riskiest untested exposures, new drifts);
`list_attack_surface` pages the rest. An intent whose parent is a finding also gets a
`chains_to` edge (Pivot). Node kinds are unchanged (`intent/fact/finding`); the Exploitation
Graph names (EntryPoint → Hypothesis/ExploitStep → Pivot → Impact) live in prompts and the UI.
Campaign `coverage {in_scope, tested, pct}` = exposures not ignored / tested or exploited.

## API (`/api/asm`, bearer-authenticated)

`GET /profiles` · `GET|POST /targets` · `GET|PUT|DELETE /targets/{id}` (PUT `scope_rules: []`
revokes; DELETE refused while campaigns use the target) · `GET /targets/{id}/summary` (KPIs) ·
`GET /targets/{id}/snapshots` · `GET /targets/{id}/drifts?snapshot_id=` · `POST /targets/{id}/scans`
(background manual scan; poll snapshots) · PUT `scan_interval_minutes` (0 = off) schedules scans ·
`GET /exposures?target_id=&task_id=&test_status=&asset_type=&min_score=&tech=&q=&has_signal=&limit=&offset=`
· `PATCH /exposures/{id}` (`ignored` | `untested`). Findings API filters by `exposure_id`.

## UI

**Attack Surface** (`/asm`): target picker, scan/edit/delete, scan schedule (off / 1 h / 6 h /
24 h / 7 d) with next scan time, four KPIs (exposed endpoints, high-risk ≥ 70, exploited /
findings linked, new drifts), filterable exposure table (real methods, Signals column with worst
severity and a tooltip, "Has scanner signal" filter, risk-factor tooltip) with ignore/restore,
Snapshot Diff tab. Navigation: Tasks, Attack Surface, Traffic, Guard; a task shows its
Exploitation Graph (no coverage tab).

## Known limits

- Manual scans (no campaign) record no HTTP evidence rows — evidence belongs to a campaign
  (marked `shortcut:` in `asm/prescan.py`).
- Tech stack comes from response headers and HTML markers only; client-side frameworks are
  detected from served markup (e.g. Angular's `<app-root>`), not from runtime rendering.
- The pre-scan is a fast baseline, not an exhaustive crawler; workers extend the surface at
  runtime with the recon skills and `register_surface_exposure`.
