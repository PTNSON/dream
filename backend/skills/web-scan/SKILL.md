---
name: web-scan
description: Load when your intent is a broad known-vulnerability pass over a web target — CVE/template scanning, web-server misconfiguration, JWT weaknesses, or recovering a GraphQL schema. Installed CLIs: nuclei, nikto, jwt_tool, clairvoyance. Broad but noisy; confirm every hit before reporting. Self-contained; load whenever this kind of sweep is the job, independent of any earlier task.
---

# Web Scan — broad vulnerability and misconfiguration sweep

Broad coverage of KNOWN issues: CVE templates, server misconfiguration, and two specialised
checks (JWT, GraphQL). Noisier and less precise than web-exploit — run it to catch what the
targeted tools do not, and CONFIRM anything it flags before reporting.

## Boundaries

| This phase DOES | This phase does NOT |
|---|---|
| Template/CVE scan, misconfig sweep, JWT, GraphQL | Hand-craft injection payloads (→ web-exploit) |
| Produce a worklist of candidates | Treat a raw scanner hit as a confirmed finding |

A nuclei/nikto hit is a CANDIDATE, not a finding. Confirm it (reproduce manually or with
the matching web-exploit tool) before `report_finding`; otherwise `record_fact`.

## Don't spin (required)

- Scope nuclei from the START (`-tags` or `-severity`). A full template run blows the ~300s
  command timeout AND tells you less than a focused one. Pick tags from the stack web-recon
  fingerprinted.
- `search_worker_traces("nuclei <host>")` before scanning — do not re-scan a host another
  worker already covered.
- If a scan times out, narrow it (fewer tags, one host) — do not re-run the identical broad
  command. Commands die at ~300s, the intent at ~600s.

## Tools

### nuclei — template-based vulnerability scan
```
nuclei -silent -jsonl -nc -u http://TARGET -severity medium,high,critical -tags sqli,xss,exposure,misconfig -rl 30
```
`-jsonl` one JSON object per hit (template-id, severity, matched-at) — easy to record.
`-tags` scope by class, `-t <dir>` a specific template set, `-severity` filter, `-rl 30`
rate-limit (be kind to the target), `-H "Cookie: session=..."` authenticated. Always scope;
never run the full template set under the timeout.

### nikto — web-server misconfiguration
```
nikto -nointeractive -h http://TARGET:PORT -Tuning 123b
```
Slow and noisy — run only after httpx/katana identified a host worth a deep pass. `-Tuning`
limits categories (1 interesting files, 2 misconfig, 3 info disclosure, b software ident),
`-Cgidirs all` to probe CGI dirs. Output is a candidate list, not findings.

### jwt_tool — JWT analysis and attacks
```
jwt_tool <JWT_STRING> -M at
```
`-M at` all attacks, `-M er` RSA key-confusion, `-M es` signature exploits. Decodes claims
and tests none/blank-alg, alg confusion (RS256→HS256), known weak keys. `--jwks
http://host/jwks.json` to supply a key set. A forged-but-accepted token is a high finding —
put the forged token + the accepting request in the PoC.

### clairvoyance — GraphQL schema recovery
```
clairvoyance -o schema.json https://TARGET/graphql
```
Recovers the schema by probing field names when introspection is disabled. Use the recovered
`schema.json` to build queries for web-exploit. Exposed introspection or a recoverable schema
is a `record_fact`; a sensitive query it enables is a finding.

## Which tool when

| Situation | Tool |
|---|---|
| Broad known-vuln / CVE template scan | `nuclei` |
| Web-server misconfig, default files, headers | `nikto` |
| You have a JWT — test signing/alg weaknesses | `jwt_tool` |
| GraphQL endpoint, introspection disabled | `clairvoyance` |

## Record what you find (required)

| Outcome | Record with |
|---|---|
| Scanner hit, CONFIRMED | `report_finding(title, detail, severity, poc, traffic_refs=[...])` |
| Scanner hit, unconfirmed / informational | `record_fact(...)` so it is not lost or over-claimed |

Take severity from the template/output; cite the captured traffic as proof.

## Definition of done → hands off

Scan output is a worklist, not a verdict. Each real hit either becomes a confirmed
`report_finding` (with traffic_refs) or is handed to **web-exploit** for confirmation. Never
report a raw nuclei/nikto hit as a finding without confirming it first.
