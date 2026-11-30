---
name: web-recon
description: Load when your intent is to understand or map a web target — confirm it is alive, fingerprint its stack/CMS/server, detect a WAF, audit TLS, or crawl and mine its JavaScript for endpoints. Installed CLIs: httpx, whatweb, wafw00f, testssl.sh, corsy, katana, jsluice. Self-contained; load whenever recon/fingerprinting/mapping is the job, independent of any earlier task.
---

# Web Recon — fingerprinting and attack-surface mapping

First contact. Establish what the target IS before touching it hard: alive?, what
stack/CMS/server/versions, is there a WAF (it changes every payload later), what does TLS
look like, and what endpoints do crawling + JavaScript reveal. Everything recorded here
feeds the later phases — do not fuzz or exploit from this skill.

## Boundaries

| This phase DOES | This phase does NOT |
|---|---|
| Identify, fingerprint, crawl, map surface | Brute-force paths/params (→ web-discovery) |
| Record stack/WAF/TLS facts + endpoint assets | Send exploit payloads (→ web-exploit) |
| One request per probe, read before next | Run template CVE scans (→ web-scan) |

You are authorized to run these tools, but keep each run scoped and read its output
before the next. Every command is captured through the evidence proxy, so a run already
counts as evidence — never re-prove it with a duplicate curl.

## Execution order

```
0. httpx-toolkit  → is it alive? base tech + status      (ALWAYS first)
1. whatweb        → CMS/framework/library + versions
2. wafw00f        → WAF present? (decides evasion later)
3. testssl.sh     → TLS posture                           (HTTPS only)
4. corsy          → CORS reflection                        (if API/XHR in use)
5. katana         → crawl endpoints (parses JS)
6. jsluice        → mine saved .js for URLs/secrets/paths
→ record every service/endpoint as an asset, every fingerprint/weakness as a fact
```

Do not advance past step 0 until the host answers; a dead host wastes every later tool.

## Don't spin (required)

- `search_worker_traces("<tool> <host>")` before a slow run — reuse another worker's
  result instead of repeating it.
- If a tool times out or returns nothing TWICE, stop. Change one thing (narrower scope,
  lower depth, different tool) or move on. Never fire the identical command a third time.
- One command per Bash call. Commands are killed at ~300s (DREAM_CMD_TIMEOUT); the whole
  intent at ~600s (DREAM_RUN_TIMEOUT) — budget accordingly.

## Tools

### httpx-toolkit — reachability + stack fingerprint (run first)
```
httpx-toolkit -silent -nc -u http://TARGET -td -sc -title
```
`-td` tech-detect, `-sc` status code, `-title` page title. Add `-json` for structured
output, `-follow-redirects`, `-ip -cdn` for hosting. The exit code is NOT a findings
signal — read stdout. Fingerprint many hosts at once with `-l hosts.txt`.

### whatweb — technology fingerprint
```
whatweb --color=never http://TARGET
```
`-a 3` aggressive (more plugins, noisier), `-a 1` passive. One URL per call. Reports CMS,
framework, JS libs, server, and often versions — record the versions as facts.

### wafw00f — WAF detection
```
wafw00f http://TARGET
```
Run before choosing exploit payloads: a detected WAF means web-exploit should prefer
xsstrike (WAF-aware) and sqlmap `--tamper`. Record the WAF vendor as a fact.

### testssl.sh — TLS configuration (HTTPS only)
```
testssl.sh --quiet --color 0 https://TARGET:443
```
Binary is `testssl.sh` (not `testssl`). Slow — scope to one host. `-p` protocols only,
`-U` all vulns (Heartbleed/ROBOT/…), `--severity HIGH` to cut noise. A weak protocol/cipher
or an expired/mismatched cert is a `record_fact` (or a low/medium finding if clearly bad).

### corsy — CORS misconfiguration
```
corsy -u http://TARGET
```
`-t 10` threads, `--headers "Cookie: session=..."` for credentialed reflection. A policy
that reflects an arbitrary or `null` Origin WITH credentials is a finding candidate.

### katana — crawl for endpoints
```
katana -silent -nc -u http://TARGET -d 3 -jc
```
`-d` depth, `-jc` crawl JS for endpoints, `-ef css,png,jpg,woff` exclude noise,
`-o endpoints.txt` to save. Lower depth if it runs long. Save discovered endpoints with
`register_surface_exposure(url, method="GET", asset_type="endpoint")`.

### jsluice — mine JavaScript
```
jsluice urls app.js
```
Modes: `urls` (endpoints), `secrets` (keys/tokens), `paths`, `query` (params). Download the
.js first (curl) or point at a crawled file; pipe to `jq` for clean output. A secret found
here is a finding; a URL is a surface exposure (`asset_type="js_route"` or `"endpoint"`).

## Which tool when

| Situation | Tool |
|---|---|
| Is it alive? what server/tech? (always first) | `httpx-toolkit` |
| Name the CMS/framework/library + versions | `whatweb` |
| Is there a WAF in front? | `wafw00f` |
| HTTPS host — protocols, ciphers, cert | `testssl.sh` |
| Does CORS reflect arbitrary/null origins? | `corsy` |
| Enumerate endpoints by crawling | `katana` |
| Pull URLs/secrets/paths out of a .js | `jsluice` |

## Record what you find (required)

The graph only gets what you write. After each useful run:

| Found | Record with |
|---|---|
| Live web service (in-scope base URL) | `register_surface_exposure(url, asset_type="endpoint", tech_stack=[...])` |
| Non-web service / reachable host:port | `record_fact(summary, detail, evidence=...)` |
| Endpoint/path (katana, jsluice) | `register_surface_exposure(url, method, asset_type="endpoint"\|"api_route"\|"js_route", params=[...])` |
| Stack/CMS/version/WAF/TLS weakness | `record_fact(summary, detail, evidence=...)` |
| Secret/token in JS | `report_finding(title, detail, severity, poc, traffic_refs=[...])` |

`register_surface_exposure` takes an in-scope URL; `asset_type` is ONLY
endpoint|api_route|js_route|api_doc|exposed_file|auth_surface|static_asset. A fingerprint or
version is a fact, not an exposure.

## Definition of done → hands off

Done when the stack/WAF/TLS are recorded as facts AND crawled endpoints are saved as
assets. That output drives:
- **web-discovery** — which paths/params to fuzz, which wordlist, whether a WAF is up
- **web-exploit** — which parameterized endpoints to test, WAF-aware or not
- **web-scan** — which nuclei tags/templates match the identified stack
