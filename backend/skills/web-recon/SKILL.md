---
name: web-recon
description: Use to identify a web target's technology stack and map its attack surface — reachability, fingerprinting (whatweb, httpx), WAF detection, CORS review, TLS checks, JavaScript analysis and crawling.
mcps:
  - recon
---

# Web Recon — fingerprinting and attack-surface mapping

Load this skill before scanning a web target. It provides the first-contact tools:
confirm the target is alive, identify its stack, WAF and TLS posture, then crawl and
mine its JavaScript for endpoints. Output of this skill feeds every later phase —
discovery (fuzzing), exploit (payload choice) and scan (template choice).

## Calling convention

Every tool below takes ONE argument named `payload`: a JSON string of the tool's
named arguments. Example:

```json
{"target": "https://example.com", "tech_detect": true}
```

Omit optional arguments to use their defaults. Multi-word flag values (headers,
cookies) go inside the `extra` string with inner quotes:

```json
{"target": "https://example.com", "extra": "-title -follow-redirects"}
```

## Tool output shape

All tools return a JSON object: `stdout` (captured output), `exit_code`,
`duration_seconds`, `truncated` (true when output hit the cap). Read the STDOUT for
results — for most recon tools the exit code is NOT a findings indicator (see each
tool's pitfalls). If `duration_seconds` equals the tool timeout and the result looks
incomplete, narrow the scope and rerun instead of trusting a partial result.

## Tools

### mcp__recon__httpx_probe — reachability and stack fingerprint

First-contact probe: is the target alive, what server/technologies does it expose.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| target | string | yes | — | URL, e.g. `http://example.com` or `http://host:3000` |
| tech_detect | bool | no | true | `-td`: fingerprint technologies |
| status_codes | bool | no | false | `-sc`: include HTTP status in output |
| json | bool | no | false | `-json`: JSON lines instead of text |
| extra | string | no | "" | More httpx flags, e.g. `-title -follow-redirects` |

Example:

```json
{"target": "https://example.com", "status_codes": true, "extra": "-title"}
```

Interpretation: `[200] https://example.com [Express]` confirms reachability + stack.
Use the reported stack to pick later tools and payloads.

Pitfalls: a dead host prints nothing — that itself is a finding ("unreachable").
`-td` results are best-effort; confirm with whatweb before trusting a version.

### mcp__recon__whatweb_scan — detailed technology fingerprint

CMS, framework, server, JS libraries and version numbers. One URL per call.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| target | string (positional) | yes | — | URL, e.g. `https://example.com` |
| extra | string | no | "" | e.g. `-a 3` for aggressive checks |

Example:

```json
{"target": "https://example.com", "extra": "-a 3"}
```

Interpretation: plugin matches appear as `Name[Version]` groups. Old/known-vulnerable
versions (e.g. specific CMS builds) are recon findings worth escalating to the scan
or exploit skills.

Pitfalls: aggressive mode `-a 3` is slower and noisier; plain mode under-reports
frameworks that hide in cookies/headers. Cross-check versions with httpx output.

### mcp__recon__wafw00f_detect — WAF fingerprint

Detect and name a web application firewall in front of the target.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| target | string (positional) | yes | — | URL, e.g. `http://example.com` |

Example:

```json
{"target": "http://example.com"}
```

Interpretation: `The site is behind Cloudflare` or `No WAF detected`. If a WAF is
present, expect payload filtering in every later phase — prefer lower-risk payloads,
pace requests, and note the WAF name in findings.

Pitfalls: exit code 0 in both outcomes — always read stdout. Detection can miss
custom rules; a "No WAF" result means "no known WAF fingerprint", not "no filtering".

### mcp__recon__corsy_scan — CORS misconfiguration check

Checks for permissive `Access-Control-Allow-Origin` reflection, null origins and
credential exposure on one URL.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| url | string | yes | — | Target URL to check |
| extra | string | no | "" | e.g. `--headers "Cookie: session=..."` for credentialed reflection |

Example:

```json
{"url": "https://example.com/api", "extra": "--headers \"Cookie: session=abc\""}
```

Interpretation: output is a report; look for `type`/`severity` entries (origin
reflection, `Access-Control-Allow-Credentials: true`). Any hit is a confirmed
misconfiguration finding.

Pitfalls: test the specific endpoints that send CORS headers (API routes), not only
the homepage. Credentialed tests need a session you already hold.

### mcp__recon__testssl_scan — TLS configuration review

Protocols, ciphers, certificate validity and known weaknesses. HTTPS hosts only.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| target | string (positional) | yes | — | Host, e.g. `example.com` or `https://example.com:8443` |
| extra | string | no | "" | e.g. `--quiet` (summary only) or `-p` (specific protocols) |

Example:

```json
{"target": "example.com", "extra": "--quiet"}
```

Interpretation: read the findings block — `TLS1`, `SWEET32`, weak ciphers,
expired/self-signed certificates. The exit code reflects severity (non-zero = issues
found); still scan stdout for the specific findings.

Pitfalls: runs long on big hosts (240s cap). Plain-HTTP hosts fail — check with
httpx first. Certificate issues on a pentest target are findings, not errors.

### mcp__recon__katana_crawl — endpoint discovery crawl

Crawls paths, links, forms and JavaScript sources to map the attack surface.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| url | string | yes | — | Starting URL (`-u`) |
| depth | int | no | 3 | Max crawl depth (`-d`) |
| js_crawl | bool | no | true | Parse JS files for endpoints (`-jc`) |
| extra | string | no | "" | e.g. `-kf all` to include robots/sitemap |

Example:

```json
{"url": "https://example.com", "depth": 3, "extra": "-kf all"}
```

Interpretation: every printed URL is a discovered endpoint. Prioritize parameterized
URLs (`?id=`, `?file=`) for the exploit skill and unlinked paths for the discovery
skill. Auth pages usually need a session — crawls from the task's existing browser
state may cover more.

Pitfalls: exit code 0 regardless of findings; empty output means the crawler was
blocked or the site is JS-heavy — retry with the browser instead. Respect the depth:
deep crawls on large apps hit the 240s cap.

### mcp__recon__jsluice_analyze — JavaScript data extraction

Extract endpoints, secrets, paths and query parameters from JS bundles.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| mode | string (positional) | yes | — | `urls`, `secrets`, `paths` or `query` |
| target | string (positional) | yes | — | JS URL or local file, e.g. `https://host/app.js` |
| extra | string | no | "" | e.g. `-R` to include uppercase-looking strings |

Examples:

```json
{"mode": "urls", "target": "https://example.com/app.js"}
{"mode": "secrets", "target": "https://example.com/vendor.js", "extra": "-R"}
```

Interpretation: `urls` → API endpoints to hand to discovery/exploit; `secrets` →
API keys/tokens (verify each before reporting — many are placeholders); `paths` →
interesting file-like strings; `query` → parameter names for arjun/dalfox.

Pitfalls: one call per mode per file; run `urls` first and follow up only on
promising bundles. Main bundles can be huge — the 40k output cap may truncate;
download the file first with your file tools and pass a local path if needed.

## run_command

`mcp__recon__run_command` executes any shell command inside the pentest container
(`command`, optional `timeout` capped at 900). Use it when a tool's fixed flags are
not enough — e.g. piping a downloaded file into jsluice, or chaining recon steps.
Everything written here about quoting applies: JSON-escape the whole command line.

```json
{"command": "cat /tmp/bundle.js | jsluice urls -", "timeout": 120}
```

## Workflow (first-contact order)

1. **httpx_probe** on the base URL — alive? stack? status codes?
2. **whatweb_scan** — concrete stack/versions to steer later phases.
3. **wafw00f_detect** — adjust payload style for everything that follows.
4. **corsy_scan** + **testssl_scan** — configuration-level findings (cheap, independent).
5. **katana_crawl** — endpoint map; feed parameterized URLs to discovery/exploit.
6. **jsluice_analyze** (`urls`, then `secrets` on promising bundles) — JS-only surface.

Record confirmed findings as you go; keep raw stdout as evidence. When endpoints
start accumulating, move to the discovery skill (fuzzing) or the exploit skill
(parameterized URLs) instead of deeper recon.

## Troubleshooting

- **Empty output / nothing reachable** — wrong scheme? try `http://` and both ports
  (httpx); a port-only target needs `http://host:port`.
- **Result cut at the cap (`truncated: true`)** — rerun with narrower scope: one
  mode, one bundle, smaller depth.
- **Tool timed out (duration ≈ timeout)** — testssl and katana are the slow ones;
  use `--quiet`, lower depth, or scan one endpoint at a time.
- **Crawler found almost nothing on a JS-heavy app** — switch to the browser MCP
  (playwright-cli skill) and enumerate by clicking; katana cannot log in.
- **Conflicting fingerprints** — prefer whatweb's aggressive pass; treat httpx `-td`
  as a hint only.
