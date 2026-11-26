# Dream frontend

Next.js (app router) + Tailwind, white theme. The UI is being rebuilt tab by tab; currently only **Tasks** exists.

## Tasks tab

- `/tasks` — task list: search, status filter, cursor paging (25/50/100), sort within page,
  quick start/pause/resume/stop/cancel-queue, create-task sheet (goal, description, workers,
  reference tasks, companies, seed first intent, start after create).
- `/tasks/<id>` — task detail, tab kept in `?tab=`:
  **Session** (MainAgent chats, planner, system audit, one channel per worker intent, live transcript),
  Overview (objective, goals, test scope, coverage, tokens, execution), Exploration paths (React Flow),
  Findings (+ evidence), Test assets, Asset coverage (radial tree, `src/lib/asset-radial.ts`), Report.

## Structure

- `src/app/tasks` — routes. `src/components/tasks` — tab panels; `session/` is the Session tab.
- `src/components/ui.tsx` — shared UI pieces. `src/components/sidebar.tsx` — navigation (`NAV`).
- `src/lib/*` — API client/hooks, types and pure graph/layout logic (covered by `tests/`).
- `src/app/api/*` + `src/lib/server/*` — server-side proxies to the Python API (keep the token off the browser).

## Run

```powershell
npm ci
npm run dev
```

Open http://127.0.0.1:8386/. Server environment:

```dotenv
DREAM_API_URL=http://127.0.0.1:8000
DREAM_API_TOKEN=the-same-internal-token-as-the-backend
```

`DREAM_API_TOKEN` is also read from the parent project's `.env`. Never expose it via `NEXT_PUBLIC_`.

## Checks

```powershell
npx tsc --noEmit
npm run build
npx --yes --package tsx@4.23.15 tsx --test tests/*.test.ts
```
