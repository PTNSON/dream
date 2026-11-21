---
name: web-extra
description: Use for targeted web checks the core pentest-tools set does not cover — technology fingerprinting, TLS, CORS, CRLF, SSTI, context-aware XSS, request smuggling, GraphQL schema recovery, API endpoint brute-forcing, JavaScript secrets, 403 bypass and open redirects.
mcps:
  - pentest-extra
---
# Web Extra Checks

Targeted checks with the pentest-extra MCP tools (`mcp__pentest-extra__*`).
Load this skill before calling them; the tools stay locked until you do.

## Workflow

1. **Fingerprint** — `whatweb_scan` on the target to identify the CMS,
   framework, server and versions before choosing payloads.
2. **TLS** — `testssl_scan` on https:// hosts for protocol/cipher/certificate
   weaknesses.
3. **Behavior checks** — `corsy_scan` for CORS misconfigurations,
   `crlfuzz_scan` for CRLF/header injection, `openredirect_scan` for open
   redirects, `nomore403_scan` to probe a 403 path for bypasses.
4. **Injection deep-dives** — `sstimap_scan` for SSTI on reflected template
   syntax, `xsstrike_scan` for context-aware XSS, `smuggler_scan` for HTTP
   request smuggling desyncs.
5. **API surface** — `clairvoyance_scan` to recover a GraphQL schema even
   without introspection; `kiterunner_scan` to brute-force API endpoints
   (wordlist /usr/share/wordlists/kiterunner/routes-small.kite).
6. **JS analysis** — `jsluice_analyze` on JavaScript files found during
   crawling (modes: urls, secrets, paths, query) to extract endpoints and
   leaked credentials.

Prefer the smallest check that answers the current question; most tools take
a single URL and return a bounded summary. Run broad or slow checks last.
