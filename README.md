# D.R.E.A.M

**Dynamic Reconnaissance and Exploitation with Autonomous Multi-agents** — an AI-agent
penetration-testing system for web applications. A team of LangGraph agents maps a target's
attack surface, then plans and runs exploitation steps, records findings with evidence and
writes reports. Backend: Python + FastAPI + PostgreSQL. Frontend: Next.js.

> **Authorization.** Only test systems you own or are explicitly authorized to test. Scope is
> enforced in code at the HTTP layer, but shell commands can still reach the network — run
> Dream in containers and point it only at authorized targets.

## Quick start

Requires Docker Desktop / Docker Engine with Compose v2.

1. Copy `.env.example` to `.env` and set a model plus its key, e.g.
   `DREAM_MODEL=openai:deepseek-flash` and `DREAM_LLM_API_KEY=…`
   (OpenAI-compatible gateways: `DREAM_LLM_BASE_URL` + `DREAM_LLM_API_KEY`).
2. Start the stack:

   ```sh
   docker compose up -d --build --wait   # first run, or after changing code
   docker compose up -d --wait           # daily start, reuses built images
   ```

3. Open **http://localhost:8386**.
4. Put your target on Dream's network and use its container name as the host, e.g.
   `docker network connect dream_default juice` → target `http://juice:3000`
   (`localhost` inside Dream means the Dream container itself).

Stop with `docker compose stop`. Logs: `docker compose logs --tail=100 api web`.

## Services

| Service     | Port (localhost only) | Role                                                                  |
| ----------- | --------------------- | --------------------------------------------------------------------- |
| `web`       | 8386                  | Next.js UI; proxies browser calls to the API through path allowlists  |
| `api`       | 8000                  | FastAPI backend, task manager, agents, recording proxy, ASM scheduler |
| `db`        | —                     | PostgreSQL (not published)                                            |
| `bootstrap` | —                     | One-shot: generates the internal API token                            |
| `dream`     | —                     | Optional CLI (`--profile cli`)                                        |

## Using the UI

- **Tasks** — create, start, pause/resume/stop campaigns. Each task has tabs:
  **Session** (agent transcripts + MainAgent chat), **Overview**, **Findings**,
  **Exploitation Graph**, **Report** (summary, downloads, _Generate detailed reports_).
- **Attack Surface** — targets, scope rules, scored exposures, snapshots and drift; manual scans.
- **Traffic** — every captured request/response; filter, resend in scope, export HAR, attach as evidence.
- **Guard** — shell-command approval queue, rules and which tools need approval.
- **System** — **Agents** (prompts, model, tool/skill/MCP bindings, triggers), **MCP** servers,
  **Skills** (browse/edit skill files), **Tools**.

## How it works

1. **Goals agent** turns the objective into goals and registers scope.
2. **ASM pre-scan** maps the target into scored exposures (endpoints, API/JS routes, docs, files…).
3. **Planner** opens intents on the riskiest exposures; a pool of **workers** claims them
   atomically and writes back facts and findings to the shared **Exploitation Graph**.
4. The loop stops when the last goal is proven or no work is left (or the deadline hits).
5. **Reporter** writes an evidence-based report per finding and classifies it by
   OWASP Top 10:2025. **MainAgent** lets you chat with and
   steer a running task.

Agents: `goals`, `planner`, `worker`, `reporter`, `mainagent`
(folds settled graph nodes into digests so planner context stays small). Prompts live in the
DB registry (seeded once from `backend/dream/prompts/`).

Skills (`backend/skills/`): `web-recon`, `web-discovery`, `web-scan`, `web-exploit`,
`api-recon`, `playwright-cli` (worker) and `owasp-top10-2025` (reporter). The backend image
bundles the pentest CLIs these skills use (ffuf, nuclei, sqlmap, katana, dalfox, …) and a
headless Chromium.

## Safety controls

- **Scope** — one policy (from the task's ASM target) guards `WebRequest`, the recording
  proxy, the browser and the ASM scanner; redirects are re-checked on every hop.
- **Guard** — every shell command passes a denylist, then a mode: `approve` (operator OKs
  each command), `deny`, or `allow`. Compose defaults to **`allow`** (lab use); set
  `DREAM_CMD_MODE=approve` for real targets.
- **Recording proxy** — all agent traffic (tools and CLIs) is stored as evidence.

## Configuration

All settings come from `.env` (see `.env.example`). Common ones:

| Variable                                               | Purpose                                                                |
| ------------------------------------------------------ | ---------------------------------------------------------------------- |
| `DREAM_MODEL`                                          | `provider:model`, e.g. `anthropic:claude-sonnet-4-5`, `openai:gpt-4.1` |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `DREAM_LLM_*` | Provider credentials / OpenAI-compatible gateway                       |
| `DREAM_WORKERS`                                        | Parallel workers per task (default 3)                                  |
| `DREAM_MAX_TASKS`                                      | Tasks running at the same time                                         |
| `DREAM_CMD_MODE`                                       | Guard mode: `approve` / `deny` / `allow`                               |
| `DREAM_PROXY`, `DREAM_BROWSER`                         | Recording proxy and headless browser on/off                            |
| `DREAM_AUTO_REPORT`                                    | Write finding reports automatically during a run                       |

## CLI

Run inside the backend container (`docker compose run --rm dream python -m dream.main …`):

```sh
--goal "<objective>" --desc "<target URL + scope>"   # new task
--resume <task>                                      # continue an interrupted task
--retest <finding> --task <task>                     # re-verify one finding
--report-findings <task>                             # (re)write reports for all confirmed findings
--report <task> --format md|json --out <file>        # export a report (no LLM call)
--logs <task> [--intent <id>] --format jsonl --out <file>   # export agent history
```

## Data and upgrades

- PostgreSQL data lives in the Docker volume **`dream_pgdata`**; reports, agent work files and
  proxy CA in host folders `out/`, `dream-work/`, `dream-proxy/` (ignored by Git).
- `schema.sql` is idempotent and re-runs on every start ("restart = migrate").
- Every `v*_dream` checkout uses the compose project name `dream`, so they **share the same
  database volume**.
- Resuming a task needs the same LangGraph/LangChain versions that wrote its checkpoints;
  rebuilding the image can upgrade them and block resume.

## Layout

```
docker-compose.yml   db + bootstrap + api + web (+ optional cli)
backend/
  schema.sql         all tables, idempotent
  api/               FastAPI routers
  dream/             agents/, engine/, prompts/, storage/, tools/, asm/ + runtime modules
  skills/            on-disk skills (SKILL.md + scripts/references)
  browser/           Playwright MCP/CLI packages
frontend/src/        app/ (pages), components/, lib/ (API clients, proxies, helpers)
docs/                design notes and API contracts (e.g. WEB_ASM.md, AGENT_REGISTRY.md)
```

More detail: [Web ASM](docs/WEB_ASM.md) · [Agent registry](docs/AGENT_REGISTRY.md) ·
[Task control](docs/TASK_CONTROL.md) · [Task recovery](docs/TASK_RECOVERY.md) ·
[Browser runtime](docs/BROWSER_RUNTIME.md) · [Traffic proxy](docs/TRAFFIC_PROXY_2026-11-21.md)
