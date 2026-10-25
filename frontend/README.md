# Dream — Frontend (Dashboard)

Next.js + Tailwind CSS + shadcn/ui. Dark-only dashboard showing a pentest task's
findings, severity breakdown and scope coverage. ScopeWeaver-style, trimmed:
**no activity feed, no theme toggle, no account UI.**

## Run (dev)

```bash
cd frontend
npm install
npm run dev
# open http://localhost:8386
```

By default it renders **mock data** (from a real run, report-8) so you see the UI
immediately — no backend required yet.

## Wire the real backend (later)

The only seam is [`src/lib/api.ts`](src/lib/api.ts). Point it at the Python API:

```bash
# frontend/.env.local
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
```

Then the dashboard fetches `GET {NEXT_PUBLIC_API_URL}/api/dashboard?task=<id>` and
expects the JSON shape in [`src/lib/types.ts`](src/lib/types.ts) (`Dashboard`).
That shape mirrors what `dream`'s `Store.report_data()` already produces, so the
Python endpoint is a thin adapter over the existing store.

If the API is down or unset, the UI falls back to mock data (fail-soft).

## Structure

```
src/
  app/
    layout.tsx        # dark-only shell
    page.tsx          # dashboard (server component, awaits getDashboard())
    globals.css       # Tailwind + fixed dark theme tokens
  components/
    ui/               # shadcn primitives (card, badge, separator)
    stat-cards.tsx    # top KPI row
    findings-panel.tsx# findings list with severity pills
    coverage-panel.tsx# coverage + severity distribution
    severity-badge.tsx
  lib/
    api.ts            # the backend seam (mock <-> real API)
    types.ts          # Dashboard contract
    mock.ts           # sample data (report-8)
    utils.ts          # cn()
```

## Adding more shadcn components

```bash
npx shadcn@latest add table dialog tabs
```
(Components land in `src/components/ui/` and are yours to edit — MIT, no AGPL.)
