---
name: web-recon
description: Use to identify a web target's technology stack and map its attack surface — fingerprinting, TLS, WAF detection, CORS review, JavaScript analysis, host probing and crawling.
mcps:
  - recon
---
# Web Recon

Targeted checks with the recon MCP tools (`mcp__recon__*`). Load this skill
before calling them; the tools stay locked until you do.

## Workflow

1. **Fingerprint** — `whatweb_scan` on the target to identify the CMS,
   framework, server and versions before choosing payloads.
2. **Liveness & stack** — `httpx_probe` on every candidate URL to confirm it
   is alive and expose headers/tech hints.
3. **TLS** — `testssl_scan` on https:// hosts for protocol/cipher/certificate
   weaknesses.
4. **WAF** — `wafw00f_detect` before sending payloads so results can be
   corrected for filtering.
5. **CORS** — `corsy_scan` for CORS misconfigurations.
6. **JS analysis** — `jsluice_analyze` on JavaScript files found during
   crawling (modes: urls, secrets, paths, query) to extract endpoints and
   leaked credentials.
7. **Crawl** — `katana_crawl` to enumerate paths, links and JS sources.

Prefer the smallest check that answers the current question; most tools take
a single URL and return a bounded summary. Run broad or slow checks last.
