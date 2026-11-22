---
name: web-recon
description: Load when you first reach a web target and need to know what it is — is it alive, what stack/CMS/server, is there a WAF, what does TLS look like, and what endpoints does crawling and its JavaScript reveal. First phase; its output feeds discovery, exploit and scan.
---

# Web Recon — fingerprinting and attack-surface mapping

First contact with a web target. Confirm it is alive, identify its stack, WAF and
TLS posture, then crawl and mine its JavaScript for endpoints. Everything you find
here feeds the later phases: discovery (what to fuzz), exploit (which payloads),
scan (which templates).

## How to run these tools

Every tool is a CLI you invoke with **`run_command`** — one shell command per call.
Output is captured AND recorded through the evidence proxy, so a tool run already
counts as evidence; you do not need to re-prove it with a separate curl. Example:

```
run_command: httpx-toolkit -silent -nc -u http://TARGET -td -sc
```

`run_command` has a wall-clock timeout (`DREAM_CMD_TIMEOUT`, ~60s by default). Keep
each run scoped; if a crawl or TLS scan needs longer, narrow it (lower depth, one
host) rather than widening it.

## Don't spin (required)

- Before a slow scan, call `search_worker_traces("<tool> <host>")` — another worker
  may already have run it; reuse the result instead of repeating it.
- If a tool times out or returns nothing **twice**, STOP repeating it. Change one
  thing (narrower scope, different tool, different flag) or move on. Never re-run the
  identical command a third time.
- One tool per `run_command`; read its output before deciding the next command.

## Record what you find (required)

A tool run is evidence, but the graph only gets what you write. After each useful run:

| What you found | Tool to record it |
|---|---|
| Live service / reachable host:port | `insert_asset(type="service", payload={...})` |
| An endpoint/path (from katana, jsluice) | `insert_asset(type="endpoint", payload={...})` |
| Stack / CMS / version / WAF / TLS weakness | `record_fact(summary, detail, evidence=...)` |

`insert_asset` types are only root_domain\|subdomain\|ip\|service\|endpoint — a
fingerprint or version is NOT an asset, use `record_fact` for it.

## Which tool when

| Situation | Tool |
|---|---|
| Is it alive? what server/tech? (always first) | `httpx-toolkit` |
| Name the CMS/framework/library + versions | `whatweb` |
| Is there a WAF in front (affects payloads)? | `wafw00f` |
| HTTPS host — protocols, ciphers, cert, weak TLS | `testssl` |
| Does CORS reflect arbitrary / null origins? | `corsy` |
| Enumerate endpoints by crawling the site | `katana` |
| Pull URLs / secrets / paths out of a .js file | `jsluice` |

## Tools

### httpx-toolkit — reachability + stack fingerprint (run first)
```
httpx-toolkit -silent -nc -u http://TARGET -td -sc
```
`-td` tech-detect, `-sc` status code. Add `-json` for structured output, `-title
-follow-redirects` via free flags. Exit code is not a findings signal — read stdout.

### whatweb — technology fingerprint
```
whatweb http://TARGET
```
Add `-a 3` for aggressive plugins (noisier, more detail). One URL per call.

### wafw00f — WAF detection
```
wafw00f http://TARGET
```
Run before choosing exploit payloads; a detected WAF means you may need evasion.

### testssl — TLS configuration (HTTPS only)
```
testssl https://TARGET:443
```
Slow; scope to one host. Add `--quiet` to trim the banner, `-p` for protocol-only.

### corsy — CORS misconfiguration
```
corsy -u http://TARGET
```
Add `--headers "Cookie: session=..."` to test credentialed reflection.

### katana — crawl for endpoints
```
katana -silent -nc -u http://TARGET -d 3 -jc
```
`-d` depth, `-jc` parse JavaScript. Lower depth if it runs long. Record discovered
endpoints with `insert_asset(type="endpoint", ...)`.

### jsluice — mine JavaScript
```
jsluice urls https://TARGET/app.js
```
Modes: `urls` (endpoints), `secrets` (keys/tokens), `paths`, `query` (params).
Target can be a URL or a local .js file you saved. Add `-R` to also match
uppercase-looking strings.

## Done when → hands off to

Recon is done once the target's stack/WAF/TLS are recorded as facts AND the crawled
endpoints are saved as assets. That output drives:
- **web-discovery** — paths/params to fuzz
- **web-exploit** — parameterized endpoints to test
- **web-scan** — stack/version to pick templates
