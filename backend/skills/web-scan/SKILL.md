---
name: web-scan
description: Use for broad automated scanning and configuration review — nuclei template matching, Nikto server checks, JWT validation and GraphQL schema recovery.
mcps:
  - scan
---
# Web Scan

Targeted checks with the scan MCP tools (`mcp__scan__*`). Load this skill
before calling them; the tools stay locked until you do.

## Workflow

1. **Known vulnerabilities** — `nuclei_scan` for template matching (noisy;
   prefer targeted flags like `-severity` and `-tags`).
2. **JWT** — `jwt_tool_test` for JWTs observed in traffic or storage.
3. **GraphQL** — `clairvoyance_scan` to recover a GraphQL schema even
   without introspection.
4. **Server configuration** — `nikto_scan` on hosts that need a deep
   server-configuration review (slow; run last).

Every tool reports `exit_code`, `stdout` and `duration_seconds`; exit code 0
is not "no findings" — read the output. Scope everything to the current
task's authorized targets.
