---
name: web-scan
description: Load when you want a broad known-vulnerability pass over a host — template-based scanning, web-server misconfiguration, JWT weaknesses, or recovering a GraphQL schema. Broad but noisy; use alongside the targeted web-exploit tools, not instead of them.
---

# Web Scan — broad vulnerability and misconfiguration sweep

Broad coverage: known-CVE templates, server misconfiguration, and two specialised
checks (JWT, GraphQL). Noisier and less precise than web-exploit — run it to catch
what the targeted tools do not, and confirm anything it flags before reporting.

## How to run these tools

Each tool is a CLI run with **`run_command`**; output is captured and proxy-recorded
as evidence. `run_command` times out around 60s (`DREAM_CMD_TIMEOUT`). nuclei and
nikto can run long — scope nuclei with `-tags`/`-severity`, and run nikto against
one host at a time.

## Which tool when

| Situation | Tool |
|---|---|
| Broad known-vuln / CVE template scan | `nuclei` |
| Web-server misconfig, default files, headers | `nikto` |
| You have a JWT — test for signing/alg weaknesses | `jwt_tool` |
| GraphQL endpoint with introspection disabled | `clairvoyance` |

## Tools

### nuclei — template-based vulnerability scan
```
nuclei -silent -jsonl -no-color -u http://TARGET -severity medium,high,critical
```
JSONL output: one object per finding (template-id, severity, matched URL). Scope
with `-tags sqli,xss,exposure` or `-t <template-dir>` to stay inside the timeout.
`-H "Cookie: session=abc"` for authenticated scans.

### nikto — web-server misconfiguration
```
nikto -nointeractive -h http://TARGET:PORT
```
Slow and noisy — run after httpx/katana identified a host worth a deep pass.
`-Tuning 123b` to limit test categories, `-Cgidirs all` to probe CGI dirs.

### jwt_tool — JWT analysis and attacks
```
jwt_tool <JWT_STRING> -M at
```
`-M at` all attacks, `er` RSA key-confusion, `es` signature exploits. Decodes
claims and tests none/blank/known keys, alg confusion. `--jwks http://host/jwks.json`
to supply a key set.

### clairvoyance — GraphQL schema recovery
```
clairvoyance https://TARGET/graphql
```
Recovers the schema by probing when introspection is disabled. `-o schema.json`
to save the recovered schema for later query building.
