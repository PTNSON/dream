---
name: web-discovery
description: Use to enumerate hidden web surface — directory and API endpoint brute-forcing, hidden parameters, 403 bypasses, open redirects and CRLF header injection.
mcps:
  - discovery
---
# Web Discovery

Targeted checks with the discovery MCP tools (`mcp__discovery__*`). Load this
skill before calling them; the tools stay locked until you do.

## Workflow

1. **Directories & files** — `ffuf_scan` with the word `FUZZ` where fuzzing
   happens. Wordlists live in `/usr/share/wordlists/` (dirb/common.txt,
   seclists/directories.txt, seclists/words.txt).
2. **API endpoints** — `kiterunner_scan` to brute-force API routes
   (wordlist /usr/share/wordlists/kiterunner/routes-small.kite).
3. **Hidden parameters** — `arjun_scan` on parameterized endpoints.
4. **Bypass** — `nomore403_scan` to probe a 403 path for bypasses;
   `openredirect_scan` for open redirects.
5. **Header injection** — `crlfuzz_scan` for CRLF/header injection.

Every tool reports `exit_code`, `stdout` and `duration_seconds`; exit code 0
is not "no findings" — read the output. Scope everything to the current
task's authorized targets.
