---
name: web-app-testing
description: Use to run automated web application security tests — probing, crawling, fuzzing, and vulnerability scanning — with the bundled pentest-tools MCP tools.
mcps:
  - pentest-tools
---
# Web Application Testing

Automated testing of a web application's attack surface with the pentest-tools
MCP tools (`mcp__pentest_tools__*`). Load this skill before calling them; the
tools stay locked until you do.

## Workflow

1. **Probe** — `httpx_probe` on every target URL to confirm it is alive and
   identify the stack (framework, server, WAF hints). Use `wafw00f_detect` to
   fingerprint a WAF before choosing payloads.
2. **Map** — `katana_crawl` to enumerate endpoints (paths, links, JS sources).
   On parameterized endpoints, run `arjun_scan` to find hidden parameters.
3. **Fuzz** — `ffuf_scan` for directories, files and parameter values; put the
   word `FUZZ` where fuzzing happens. Common wordlists live in
   `/usr/share/wordlists/` (dirb/common.txt, seclists/directories.txt,
   seclists/words.txt, seclists/api-endpoints.txt, seclists/parameters.txt).
4. **Inject** — `sqlmap_scan` on parameterized URLs found above;
   `dalfox_scan` for reflected XSS; `jwt_tool_test` for JWTs observed in
   traffic or storage.
5. **Broad scan** — `nuclei_scan` for known-vulnerability template matching
   (noisy; prefer targeted flags like `-severity` and `-tags`).
6. **Deep misconfiguration pass** — `nikto_scan` on hosts that need a
   server-configuration review (slow; run last).

## Rules of thumb

- Every tool reports `exit_code`, `stdout` and `duration_seconds`. Exit code 0
  is not "no findings" — read the output.
- Scope everything to the current task's authorized targets.
- Start fast and targeted, then widen: probe → crawl → fuzz → inject → scan.
- `run_command` inside pentest-tools can run any installed CLI directly
  (e.g. chaining tools or reading files the wrappers do not expose).
- Interpret results in context before reporting: a 403 on a fuzzed path is a
  lead, not a vulnerability.
