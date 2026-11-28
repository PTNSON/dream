# Spec Delta: Web ASM Recon V2 — OpenAPI, header analysis, light vuln scan, scheduled scans

Status: implemented (2026-11-28) — open questions resolved with the defaults

## Objective

Bring Dream's Web ASM closer to reNgine's recon depth **for a single web-app origin**, so the
planner gets a richer, better-ranked attack surface. Promotes two items from `SPEC.md`
"Out of Scope (Deferred)": external scanners (nuclei) and scheduled ASM scans.

Four capabilities (chosen by the operator 2026-11-28):

1. **OpenAPI/Swagger parsing** — turn a discovered API doc into real `api_route` exposures with
   method + parameters.
2. **Header / cookie / CORS / WAF analysis** — passive, from responses the scan already fetched.
3. **Light vulnerability scan** — nuclei / dalfox / crlfuzz as *candidate* signals that raise
   `exposure_score`; agents confirm and chain them.
4. **Periodic scans** — per-target interval; drift shows up in the existing KPI and diff tab.

Explicitly not taken from reNgine: subdomain/port/WHOIS/related-domain discovery (breaks the
exact-origin scope model), OSINT, S3, HackerOne, RBAC, toolbox, LLM write-ups, notifications.

## Current Behavior

See `SPEC.md` §Web ASM and `docs/WEB_ASM.md`. Scanner (`asm/scanner.py`) fetches `/`, mines JS
bundles via the api-recon parsers, probes profile paths, filters the SPA fallback, detects tech
from `Server`/`X-Powered-By`/markup, optionally probes discovered routes for auth. Every request
goes through `_scoped_do`. Every item is `GET`. Scans run at campaign start (pre-scan) or on
`POST /api/asm/targets/{id}/scans`. No external binaries, no scheduling.

## New Behavior

### 1. OpenAPI/Swagger parsing (`asm/openapi.py`, new)
- After probing, for each found `api_doc` item: fetch the spec (the doc URL itself if JSON,
  then `<doc>/swagger.json`, `<doc>/openapi.json`, and the embedded `swaggerDoc` in
  `<doc>/swagger-ui-init.js` — Juice Shop serves the latter). All fetches via the injected scoped
  fetch and inside `max_requests`.
- Parse OpenAPI 3 and Swagger 2 `paths`: one exposure per **(path, method)**, `asset_type`
  `api_route` (or `auth_surface` if the path matches `AUTH_PATH`), `params` = path + query +
  body-schema property names, `auth_required` = true when the operation/global `security` is
  non-empty. `servers`/`basePath` honoured only when same-origin; otherwise paths are rebased onto
  the target origin (never re-homed to another host).
- Scanner items gain a `method` (default `GET`); the item key becomes (identifier, method).
- Profile flag `openapi: true|false` (on in both bundled profiles; costs ≤ 4 requests per doc).

### 2. Header / cookie / CORS / WAF analysis (passive, no extra requests)
From each response already observed, per item, add `risk_factors` (scored in `scoring.py`):

| Signal | Applies to | Score |
|---|---|---|
| `missing_csp`, `missing_xfo` (no CSP `frame-ancestors` and no `X-Frame-Options`) | HTML responses | +5 each |
| `missing_hsts` | https origins only | +5 |
| `cookie_no_httponly`, `cookie_no_secure` (Secure only on https), `cookie_no_samesite` | responses with `Set-Cookie` | +5 each, cap +10 |
| `cors_wildcard` (`ACAO: *`) / `cors_reflect_credentials` (ACAO echoes Origin + `ACAC: true`) | any | +5 / +20 |
| `verbose_error` (stack-trace markers in body on 5xx) | any | +10 |

Header-hygiene points are capped at +20 per exposure so a site with no CSP does not flatten the
ranking. WAF detection is header/cookie fingerprinting only (Cloudflare `cf-ray`, AWS ALB/WAF
`awselb`, Akamai, Sucuri `x-sucuri-id`, Imperva `incap_ses`, F5 `BIGipServer`) → added to
`tech_stack` as `WAF:<name>`. `wafw00f` is **not** run (unproxied traffic).

### 3. Light vulnerability scan (`asm/vulnscan.py`, new) — profile `full-api-tech-recon` only
- Runs after surface discovery, **only if** the binary is on `PATH` (`nuclei`, `dalfox`,
  `crlfuzz` are already in the backend image); a missing binary is a recorded skip, not an error.
- **Scope: every tool is forced through Dream's scoped recording proxy** (`proxy.py`; it refuses
  out-of-scope requests and records evidence) via its explicit proxy flag (`nuclei -proxy`,
  `dalfox --proxy`, `crlfuzz -x`) *and* `HTTP(S)_PROXY`. If no scoped proxy is available, the
  whole step is skipped with reason `no scoped proxy`. Tools only receive exposure URLs that
  already passed scope.
- Inputs and limits (profile `vuln_scan:` block): top-N exposures by score (default 25); dalfox
  only on exposures with params; crlfuzz only on the origin root; rate limit (default 10 rps);
  wall-clock budget for the whole step (default 240 s); each process killed on budget expiry.
- **Nuclei templates ship in-repo** (`asm/nuclei_templates/`, a small curated set:
  exposed-panels/files, misconfig, CORS, open redirect, error disclosure). Run with `-duc -ni`
  (no update check, no interactsh) so nothing is downloaded from GitHub; if a system template
  directory exists, add it filtered by `-tags exposure,misconfig,xss,sqli -severity medium+`.
  *Implemented without the system-template branch: none is installed in the image (YAGNI).*
- Results are **candidates**, stored on the exposure as `signals` (new JSONB column:
  `[{tool, id, name, severity, matched_url}]`, deduped by (tool, id)) and as risk factors:
  critical/high +25, medium +15, low/info +5, cap +30 per exposure. A hit on a URL with no
  exposure creates one (`source='asm_prescan'`). They are **never** written as findings.
- The planner's `attack_surface` rows include `signals`, and the planner prompt says these are
  unconfirmed scanner candidates to verify first.

### 4. Periodic scans
- `asm_targets` gains `scan_interval_minutes INT NULL` (NULL = off; min 30, max 10080) and
  `next_scan_at timestamptz NULL`; set via `PUT /api/asm/targets/{id}` (`scan_interval_minutes`).
- An API-lifespan loop wakes every 60 s and **atomically claims** due targets
  (`UPDATE … SET next_scan_at = now() + interval WHERE next_scan_at <= now() … RETURNING`, so two
  API processes never double-scan), then starts the same manual scan the POST route starts
  (shared helper; still refused while a scan of that target is running). A failed scan keeps the
  schedule. Revoked scope (`[]`) → the scan fails at the scope gate, as today.
- UI: interval selector (Off / 1h / 6h / 24h / 7d) and "next scan" time on the target header.

### UI (ASM page)
- Exposures table: method column shows real methods; new "Signals" column (count + worst
  severity, tooltip lists them); risk-factor tooltip shows header/CORS factors.
- Filter: "Has scanner signal". Target header: interval selector + next scan.

## Success Criteria

- Unit tests (fake fetch / fake tool runner, no network):
  - Swagger 2 + OpenAPI 3 + Juice-style `swagger-ui-init.js` fixtures → expected (path, method,
    params, auth) items; off-origin `servers` URL is rebased, never followed.
  - Header fixtures → each factor fires exactly when expected; header cap holds; WAF detected.
  - Vuln step: binary missing → skipped; no proxy → skipped; tool JSONL fixtures → signals +
    score bump; budget expiry kills the process; tool args always contain the proxy flag.
  - Scheduler claim: two concurrent claimers on one due target → exactly one scan.
- `test_asm_scope.py` (T4 gate) still passes; a new test asserts an out-of-scope URL handed to
  the vuln step is refused by the proxy and produces no signal.
- Full backend suite: no new failures vs baseline. Frontend `npm run build` passes.
- Live on Juice Shop (`dream4` stack): full profile yields ≥ 30 additional `api_route` exposures
  from `/api-docs` with methods other than GET; at least one header factor and at least one
  nuclei signal from the bundled templates; total scan time ≤ 6 min; proxy evidence shows no
  out-of-scope request. A 30-min schedule runs once on its own.

## Boundaries (deltas only)

- Always: route every byte of tool traffic through the scoped proxy; treat tool output as
  untrusted data (parse JSONL defensively, cap sizes); schema changes idempotent.
- Ask first: adding binaries to the image, enabling the vuln step in `quick-web-surface`,
  turning scanner signals into findings automatically.
- Never: run `wafw00f`/raw-socket tools outside the proxy; download nuclei templates at scan time;
  report a scanner candidate as a finding without an agent confirming it.

## Open Questions (defaults proposed)

1. **Manual (non-campaign) scans and the proxy.** Campaign pre-scans already run inside a task
   process with its scoped proxy. Manual/scheduled scans run in the API process, which has none.
   *Default:* start a short-lived scoped proxy (`ManualScanStore`, OS-assigned port) for the vuln
   step only, one at a time (a lock; a second concurrent manual vuln step waits). Alternative:
   vuln step only in campaign pre-scans.
2. **Pre-scan duration at campaign start.** The vuln step adds up to 240 s before the planner
   starts. *Default:* keep it (profile is opt-in; quick profile is unchanged).
3. **Bundled nuclei template set** — ~10–15 small templates written for this repo (no copying
   from upstream templates). *Default:* yes.

## Plan sketch (each step keeps build + tests green)

R1 scanner `method` + OpenAPI parser → R2 header/CORS/WAF factors + scoring → R3 schema
(`signals`, schedule columns) + store/reads/API → R4 vuln step + proxy wiring + bundled templates
→ R5 scheduler loop → R6 UI (signals, method, schedule) → R7 docs (`WEB_ASM.md`, CLAUDE.md) +
full suite + live Juice Shop run.
