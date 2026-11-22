<!-- Generated: 2026-11-22 | frontend/ (Next.js app router, port 8386) | ~450 tokens -->
# Frontend

Next.js (app router) dashboard in `frontend/src`. Talks to the API
(`DREAM_API_URL`); standalone `node server.js` in the web container.

## Pages (src/app/<route>)
tasks · workspace · findings · assets · traffic · tool-executions ·
llm-recordings · system (agents, LLM, skills, interception rules, asset
blocking, approval records, notifications) · api (route handlers / BFF).

## Structure
- src/components/{features,system,tasks,ui} — feature + shadcn-style ui.
- src/lib/ (+ lib/server) — API client, helpers, server-side fetch.
- src/app/api — Next route handlers proxying to the backend API.

## Key flows
System → Agent panel edits per-agent prompt/tools/MCP/skills (registry API).
System → Interception rules / Asset blocking → governance API.
Tasks → create task (goal+scope), watch exploration graph, findings, traffic.
