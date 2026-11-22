---
name: web-discovery
description: Use to enumerate hidden web surface — directory and API endpoint brute-forcing (ffuf, kiterunner), hidden parameter discovery (arjun), 403 bypass (nomore403), open redirects and CRLF injection checks.
mcps:
  - discovery
---

# Web Discovery — hidden surface enumeration

Load this skill when recon has confirmed a live target and you need to find what is
not linked anywhere: directories, API routes, hidden parameters and misconfigured
access paths. Output feeds the exploit skill (parameterized endpoints) and produces
findings directly (403 bypass, open redirect, CRLF).

## Calling convention

Every tool below takes ONE argument named `payload`: a JSON string of the tool's
named arguments. Example:

```json
{"url": "https://example.com/FUZZ", "extensions": ".php,.bak"}
```

Omit optional arguments to use their defaults. Multi-word flag values go inside the
`extra` string with inner quotes:

```json
{"url": "https://example.com/FUZZ", "extra": "-rate 100 -t 40"}
```

## Tool output shape

All tools return a JSON object: `stdout`, `exit_code`, `duration_seconds`,
`truncated`. Findings live in stdout; for every tool here an empty stdout normally
means "nothing found", not an error. If `duration_seconds` equals the timeout, the
run was cut short — narrow the wordlist/scope and rerun.

## Tools

### mcp__discovery__ffuf_scan — directory and file brute force

Fast fuzzing of paths, files and parameter values. The URL must contain the literal
`FUZZ` where fuzzing happens.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| url | string | yes | — | Target URL containing `FUZZ`, e.g. `https://host/FUZZ` or `https://host/?q=FUZZ` |
| wordlist | string | no | /usr/share/wordlists/dirb/common.txt | Wordlist path, e.g. `/usr/share/wordlists/seclists/directories.txt` |
| match_codes | string | no | "200,204,301,302,307,401,403" | Comma list of status codes to report |
| extensions | string | no | "" | Comma list, e.g. `.php,.bak` |
| extra | string | no | "" | e.g. `-rate 100 -t 40` |

Examples:

```json
{"url": "https://example.com/FUZZ", "extensions": ".php,.bak", "extra": "-rate 100"}
{"url": "https://example.com/api/FUZZ", "wordlist": "/usr/share/wordlists/seclists/directories.txt"}
```

Interpretation: each printed line is `status  size  wordcount  lines  path`. Real
hits differ from the site's uniform 404 size — compare sizes, and manually verify
interesting statuses (401/403 entries are themselves findings candidates).

Pitfalls: `FUZZ` is mandatory in the URL — the tool errors if you forget it.
Never fuzz the whole host at once if the app is large; target subpaths (`/api/`,
`/admin/`) with smaller wordlists. 404-200 sites (SPAs) make size comparison the
only signal — add `-fs <size>` via extra to filter the SPA's catch-all size.

### mcp__discovery__kiterunner_scan — API route brute force

Compiled wordlists of routes, methods and parameterized paths built for REST APIs.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| url | string (positional) | yes | — | Base URL, e.g. `http://host:3000` |
| wordlist | string | no | /usr/share/wordlists/kiterunner/routes-small.kite | Compiled `.kite` wordlist |
| extra | string | no | "" | e.g. `-x 20` concurrency, `--fail-status-codes 400,500` |

Example:

```json
{"url": "http://example.com:3000", "extra": "-x 20"}
```

Interpretation: rows of `METHOD  status  path`. API hits that return 200/401/403 on
specific methods (where others 404) are real routes — 401/403 routes are prime
candidates for nomore403.

Pitfalls: slow on large lists (240s cap) — keep the default list first, then
rerun with `routes-large.kite` only if you have time. Output cap 30k can truncate
noisy scans; add `--fail-status-codes 404` to cut the noise.

### mcp__discovery__arjun_scan — hidden parameter discovery

Finds HTTP parameters an endpoint accepts but the UI never sends.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| url | string | yes | — | Target URL, e.g. `http://host/endpoint` |
| method | string | no | GET | `GET` or `POST` |
| extra | string | no | "" | e.g. `--header "Cookie: session=abc"` for auth'd endpoints |

Example:

```json
{"url": "https://example.com/api/search", "method": "POST", "extra": "--header \"Cookie: session=abc\""}
```

Interpretation: `Parameters found: [...]` — each is a hidden parameter. Test each
with the exploit skill (sqlmap/dalfox/sstimap) before reporting; arjun finds the
names, not the vulnerabilities.

Pitfalls: run with `--stable` (fixed) — results are slow but reliable. An auth'd
endpoint without a session cookie returns nothing useful; pass the cookie you
already hold via extra.

### mcp__discovery__nomore403_scan — 403/401 bypass

Tries header tricks, method switching, path case and encoding variations against a
protected resource.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| url | string | yes | — | Full URL of the protected resource, e.g. `https://host/admin` |
| extra | string | no | "" | e.g. `-H "Cookie: session=..."` for authenticated checks |

Example:

```json
{"url": "https://example.com/admin", "extra": "-H \"Cookie: session=abc\""}
```

Interpretation: pairs of `status → bypassed-status  URL`. Any line where a variation
returns a non-403 status (200/302) on a protected path is a real access-control
finding — verify manually with your HTTP tools and record it.

Pitfalls: without a session the baseline is usually 401/403 from the login flow;
a "bypass" to a login page is NOT a bypass — check where the variation actually
lands before reporting.

### mcp__discovery__openredirect_scan — open redirect check

Fires a payload list at a redirect parameter and reports which payloads get
reflected and followed.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| url | string | yes | — | URL with the redirect parameter, e.g. `http://host/redirect?url=https://example.com` |
| extra | string | no | "" | e.g. `-p payloads.txt` for a custom payload list |

Example:

```json
{"url": "https://example.com/login?next=https://example.com"}
```

Interpretation: output marks payloads that produced a redirect to an attacker
controlled location. A hit = confirmed open redirect finding; include the payload
that worked as evidence.

Pitfalls: only meaningful on endpoints that actually redirect (login `next=`,
`returnUrl`). If the app uses POST, this tool cannot reach it — collect the request
in your traffic view and test manually.

### mcp__discovery__crlfuzz_scan — CRLF injection check

Detects parameters where `%0d%0a` sequences are reflected into response headers
(header injection, log forging).

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| url | string | yes | — | Target URL, e.g. `http://host/path?param=value` |
| method | string | no | "" | HTTP method override, e.g. `POST` |
| extra | string | no | "" | e.g. `-c` to scan every cookie value |

Example:

```json
{"url": "https://example.com/search?q=test", "extra": "-c"}
```

Interpretation: prints vulnerable URLs with the injected payload. A hit = header
injection finding; note the exact parameter and payload.

Pitfalls: test parameters that flow into headers or redirects (`Location`,
`Set-Cookie`); arbitrary query params that only render in the body are usually not
CRLF sinks and will just show no result.

## run_command

`mcp__discovery__run_command` executes any shell command inside the pentest
container (`command`, optional `timeout` capped at 900). Use it for custom
wordlists, output post-processing (grep/sort unique) or chaining:

```json
{"command": "ffuf -u https://example.com/FUZZ -w /usr/share/wordlists/seclists/directories.txt -mc 200,302 -o /tmp/ff.json", "timeout": 200}
```

## Workflow

1. Take recon's crawl output and split the target surface into: static paths
   (`/admin`, `/api`), JS-revealed API prefixes, and parameterized endpoints.
2. **ffuf_scan** on path prefixes (start with the API prefix — richest targets).
3. **kiterunner_scan** on the API base URL — method-based routes ffuf misses.
4. **arjun_scan** on endpoints that take parameters but seem to ignore some.
5. **nomore403_scan** on every 401/403 path found in steps 2–3.
6. **openredirect_scan** / **crlfuzz_scan** on redirect/header-driven parameters.
7. Send every parameterized endpoint (found or hidden) to the exploit skill.

Record findings as they are confirmed; a directory listing, an unprotected admin
route or a bypass is a finding by itself — do not wait for exploitation.

## Troubleshooting

- **ffuf: nothing but 404s** — SPA catch-all? add `-fs <size>` of the standard 404
  via extra; or the app needs cookies — pass `-H "Cookie: ..."` via extra.
- **kiterunner: zero rows** — API may sit on a different port/subdomain; check
  recon's httpx/katana output. Also try `routes-large.kite`.
- **Result truncated** — the wordlist is too big for the cap; split by path prefix
  or use smaller wordlists (`raft-small-words`).
- **Tool timed out** — ffuf/kiterunner on huge lists: lower `-rate`, add
  `--fail-status-codes` filters, or shard by first letter via wordlists.
- **"Parameters found" but no behavior change** — not a vulnerability; only a
  candidate list. Escalate to exploit tools, do not report as a finding.
