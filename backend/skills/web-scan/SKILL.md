---
name: web-scan
description: Use for broad automated scanning and configuration review — nuclei template matching, Nikto server checks, JWT analysis and GraphQL schema recovery.
mcps:
  - scan
---

# Web Scan — broad vulnerability and configuration scanning

Load this skill for breadth: run known-vulnerability templates against targets,
deep-check server configuration, validate JWTs you collected, and recover GraphQL
schemas. Use it after recon/discovery identified the surface, or when a token or
GraphQL endpoint needs dedicated analysis.

## Calling convention

Every tool below takes ONE argument named `payload`: a JSON string of the tool's
named arguments. Example:

```json
{"target": "https://example.com", "severity": "medium,high,critical"}
```

Omit optional arguments to use their defaults. Multi-word flag values go inside
the `extra` string with inner quotes:

```json
{"target": "https://example.com", "extra": "-H \"Cookie: session=abc\""}
```

## Tool output shape

All tools return a JSON object: `stdout`, `exit_code`, `duration_seconds`,
`truncated`. Nuclei prints JSON lines (one object per finding); the other tools
print text reports. Empty output usually means "no findings" — check each tool's
pitfalls for its exact semantics.

## Tools

### mcp__scan__nuclei_scan — known-vulnerability template matching

Scans a URL against the nuclei template set. JSON lines: one object per finding
with `template-id`, `severity`, `matcher-name` and `matched-at`.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| target | string | yes | — | Target URL (`-u`) |
| severity | string | no | "" | Comma list, e.g. `"low,medium,high,critical"`. Empty = all |
| tags | string | no | "" | Template tags, e.g. `"sqli,xss,exposure"`. Empty = all |
| template | string | no | "" | Specific template file/dir. Empty = default set |
| extra | string | no | "" | e.g. `-H "Cookie: session=abc"` for authenticated scans |

Examples:

```json
{"target": "https://example.com", "severity": "medium,high,critical"}
{"target": "https://example.com", "tags": "exposure,misconfig", "extra": "-H \"Cookie: session=abc\""}
```

Interpretation: each JSON line is a candidate finding. Verify each with your HTTP
tools before recording — template matches can be false positives (version-echo
checks, generic exposure). Prefer recording confirmed ones with `template-id` and
`matched-at` as evidence.

Pitfalls: nuclei exits 0 when nothing matched — empty output = no template hits
(by design). Untargeted scans against a full host can hit the 240s cap; use
`severity` + `tags` to keep runs short. Auth'd areas need a cookie via extra.

### mcp__scan__nikto_scan — server configuration review

Slow, deep misconfiguration scanner: outdated software, default files, insecure
headers.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| host | string | yes | — | Target host, e.g. `http://host:port` |
| tuning | string | no | "" | Test categories, e.g. `"123b"`. Empty = all |
| extra | string | no | "" | e.g. `-Cgidirs all` |

Example:

```json
{"host": "http://example.com", "tuning": "123b"}
```

Interpretation: lines are `+ <finding>: <detail>` (positive) and `- <note>` (noise).
Positive lines map to real configuration issues (default files present, missing
headers, old server versions) — verify each with your HTTP tools, then record.

Pitfalls: 240s may not finish a full scan on a big app — ALWAYS pass `tuning` to
limit categories unless the task explicitly needs a full pass. Very noisy: most
output is informational notes; only the `+` lines are candidate findings.

### mcp__scan__jwt_tool_test — JWT analysis and attacks

Decodes claims and tests algorithm confusion, weak/none signing, key confusion
and common misconfigurations.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| token | string (positional) | yes | — | The JWT string to test |
| mode | string | no | at | Attack mode: `at` = all attacks, `er` = RSA key-confusion, `es` = signature exploits |
| extra | string | no | "" | e.g. `--jwks http://host/jwks.json` |

Examples:

```json
{"token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature"}
{"token": "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxIn0.signature", "mode": "er", "extra": "--jwks https://example.com/jwks.json"}
```

Interpretation: prints decoded claims first (useful by itself — expired tokens,
weak roles, missing `exp`), then attack results. A working attack line (e.g.
"successful" none-alg or key-confusion sign) = confirmed JWT finding; include the
forged token as evidence.

Pitfalls: 120s is enough for `at` mode only on short tokens; `er` with a remote
JWKS can be slow. Feed it REAL tokens you collected (traffic view, browser
storage) — a token you made up proves nothing.

### mcp__scan__clairvoyance_scan — GraphQL schema recovery

Recovers a GraphQL schema when introspection is disabled, by probing wordlist
queries and reading error differences.

| Arg | Type | Required | Default | Meaning |
|---|---|---|---|---|
| url | string (positional) | yes | — | GraphQL endpoint, e.g. `https://host/graphql` |
| extra | string | no | "" | e.g. `-o schema.json` to save the recovered schema |

Example:

```json
{"url": "https://example.com/graphql", "extra": "-o /tmp/schema.json"}
```

Interpretation: prints the recovered schema (types, fields). A recovered schema
on an introspection-disabled endpoint is itself a finding (information exposure);
then mine it for dangerous queries (user lists, IDOR-style fields) to test with
your HTTP tools.

Pitfalls: only works against real GraphQL endpoints — verify with a quick
`{"query":"{__typename}"}` POST through your HTTP tools first. Recovery is
wordlist-bound: fields outside the wordlist stay invisible, so treat the schema
as partial.

## run_command

`mcp__scan__run_command` executes any shell command inside the pentest container
(`command`, optional `timeout` capped at 900). Use it for post-processing nuclei
JSONL or running extra templates:

```json
{"command": "nuclei -u https://example.com -t cves/ -severity critical -jsonl -silent | head -50", "timeout": 240}
```

## Workflow

1. **nuclei_scan** on recon/discovery's confirmed endpoints first — with
   `severity` and `tags` narrowed to the app's stack. Breadth with speed.
2. Verify template hits with your HTTP tools; record confirmed ones.
3. **nikto_scan** on one key host (with `tuning`) when the task needs a
   configuration pass — headers, defaults, outdated software.
4. **jwt_tool_test** on every JWT collected from traffic/browser during recon.
5. **clairvoyance_scan** when recon/discovery showed a `/graphql` or `/api/graphql`
   endpoint.
6. Anything that looks exploitable (an endpoint + a class) goes to the exploit
   skill; new hidden paths go to the discovery skill.

## Troubleshooting

- **nuclei: empty output** — no template matches OR the run got blocked; retry
  the same URL with `tags` unset once before concluding.
- **nuclei run cut at cap** — too many low-severity matches; raise `severity` to
  `"medium,high,critical"` and rerun.
- **nikto times out** — expected on big apps; rerun with `tuning: "1"` (file
  checks) or a single category until you get the pass you need.
- **jwt_tool: nothing beyond decoded claims** — the token is properly signed;
  the claims themselves may still be findings (expired/missing exp, over-broad
  roles).
- **clairvoyance: errors only** — the endpoint may require a specific
  content-type or auth header; test manually with your HTTP tools.
