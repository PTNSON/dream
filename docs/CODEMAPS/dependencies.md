<!-- Generated: 2026-11-22 | external services & integrations | ~450 tokens -->
# Dependencies

## Runtime services
- PostgreSQL 16 — primary store (two graphs, registry, governance).
- LLM provider — Anthropic / OpenAI via langchain (init_chat_model); any
  OpenAI-compatible gateway (e.g. DeepSeek) via DREAM_LLM_BASE_URL/API_KEY.
- mitmproxy — recording proxy, captures tool traffic as evidence (DREAM_PROXY=1).
- Playwright + @playwright/mcp — browser automation as an MCP server (gated skill).

## Bundled pentest CLI toolchain (backend image, Kali base)
Invoked by agents via run_command. recon: httpx, whatweb, wafw00f, testssl,
corsy, katana, jsluice. discovery: ffuf, arjun, kiterunner(kr), crlfuzz,
nomore403, OpenRedireX. exploit: sqlmap, dalfox, xsstrike, sstimap, smuggler.
scan: nuclei, nikto, jwt_tool, clairvoyance. Wordlists under /usr/share/wordlists.

## Python (backend/requirements.txt)
langgraph · langchain(+anthropic/openai) · asyncpg · httpx · mcp · fastapi ·
uvicorn · mitmproxy · google-re2 (interceptor patterns) · PyYAML · ddgs(optional).

## Targets (not started by compose)
OWASP Juice Shop (benchmark target) runs as a separate container on :3000.

## Node (frontend)
Next.js 22 runtime, shadcn-style UI. Browser deps copied into backend image too
(Playwright). See [dependencies for the toolchain build in backend/Dockerfile].
