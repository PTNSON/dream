# Dream frontend

Next.js + React + Tailwind. The current UI is a light operational Dashboard with a
shared sidebar. Navigation icons use Phosphor; existing legacy components still
retain their original icon dependency.

## Dashboard components

Dropdowns and single-select filters use Radix primitives adapted from Tremor Raw.
The stacked token chart uses Recharts with pointer/keyboard tooltips. CSS Modules
keep the reviewed white theme and crisp selected states without migrating the
project's Tailwind 3 setup. Only the controls needed on Dashboard are included.
See [component sources and licenses](THIRD_PARTY_NOTICES.md).

## Local preview

```powershell
npm ci
npm run dev -- --turbopack
```

Open http://127.0.0.1:8386/ for Dashboard or `/sidebar-preview` to review the sidebar.
Turbopack is used locally because the project path contains `#`, which caused the
Webpack build to misinterpret dependency paths. Production build is not yet verified.

## Data connection

The browser calls the same-origin `/api/overview?days=7` or `days=30`. That Next.js
route forwards a read to the Python backend and keeps the shared token on the server.
Supported windows are 7, 30, 90, 180 and 365 days; the default is 30.

Server environment configuration:

```dotenv
DREAM_API_URL=http://127.0.0.1:8000
DREAM_API_TOKEN=the-same-internal-token-as-the-backend
```

For local development the server can also read `DREAM_API_TOKEN` from the parent
project's `.env`. Do not put the token in a `NEXT_PUBLIC_` variable. No login screen
is required for the internal deployment.

Dashboard follows the reviewed layout: five KPI cards, recorded LLM token usage,
activity feed/findings, a task table with goal progress and in-flight intents, then
asset distribution, HTTP status codes and system configuration. Text is dark; empty
states have no decorative images or icons. The window/model controls filter token
history; KPI counts stay all-time. Missing token metadata is explicit and never estimated.
IDs remain strings. Goal progress and inventory are distinct from task coverage.

The page refreshes every 30 seconds while visible, plus a manual refresh control.
Loading, empty, offline and stale states are explicit. The product has no mock fallback.
Dashboard, Tasks and the five System modules are available in the working shell.

## System

Open `/system/llm`, `/system/agents`, `/system/mcp`, `/system/skills` or
`/system/tools`. The authenticated same-origin registry bridge keeps the API token
server-side. Configuration, prompt revisions, assignments and MCP discovery use
real backend APIs. Installed skill files and built-in tool schemas are read-only.
See [System UI and verification](../docs/SYSTEM_UI_2026-11-10.md).

## Checks

```powershell
npx tsc --noEmit
```

Backend contract and test details: [Dashboard UI](../docs/DASHBOARD_UI_2026-11-05.md).


## Tasks

Open `/tasks` to list/create tasks and `/tasks/<id>` to review a task. Creation is a draft by default; `Start after creating` is explicit. The detail view provides lifecycle controls, overview/goals, recorded model/tool activity, sessions, findings/evidence, task-bound MainAgent chat and reports.

The same-origin `/api/tasks` bridge maps to the existing backend task-list/read/control/chat/report endpoints. It keeps the shared token server-side and preserves bigint IDs. List refresh is 10 seconds; task detail refresh is 5 seconds while visible. There is no mock fallback and no automatic execution when opening a page.

Component choices and validation: [Tasks UI](../docs/TASKS_UI_2026-11-06.md).

```powershell
npx tsc --noEmit
npx --yes --package tsx@4.23.15 tsx --test tests/task-proxy.test.ts tests/task-state.test.ts
```

Live local setup and verified real-agent run: [2026-11-06 smoke result](../docs/LOCAL_AGENT_SMOKE_2026-11-06.md).

Tasks now defaults to the grouped agent Session workspace and includes Exploration paths, Broadcast board, Test assets, Asset coverage and Retests. See [Tasks workspace revision](../docs/TASKS_WORKSPACE_2026-11-06.md) for the component choices, real API contracts and verification. Graph code is loaded on demand; graph snapshots refresh every 15 seconds and the selected transcript tails recorded events every 3 seconds.
