# Plan: Web ASM Refactor — implementation strategy

Source of truth: [`SPEC.md`](../SPEC.md). This plan adds the dependency graph, risk/mitigation,
and verification checkpoints behind the spec's 9-step sequence. Task checklist: [`todo.md`](./todo.md).

## Components & dependency order

```
                    ┌─────────────────────────────────────────────┐
  (1) schema +      │ asm_targets / asm_snapshots / asm_exposures  │  additive first:
      findings FK   │ asm_drifts  (+ findings.exposure_id)         │  old asset tables KEPT
                    └───────────────┬─────────────────────────────┘
                                    ▼
  (2) storage ── AsmMixin (storage/asm.py) + scoring/identity (asm/scoring.py)
                                    ▼
  (3) scan ────── asm/profiles.py + profiles/*.yaml + asm/scanner.py + asm/prescan.py
                                    │
          ┌─────────────────────────┼──────────────────────────┐
          ▼                         ▼                            ▼
  (4) scope rewire        (5) API router swap          (6) engine/agent loop
   scope.py ← asm_targets  api/asm.py replaces           planner reads top exposures,
   task_manager pre-scan   asset_management; overview/    worker links exposure_id +
                           graph_reader read ASM          register_surface_exposure tool
          └─────────────────────────┼──────────────────────────┘
                                    ▼
  (7) frontend ASM page (lib/asm.ts, components/asm, app/asm) + sidebar swap
                                    ▼
  (8) frontend relabels + remove Coverage Graph tab
                                    ▼
  (9) DROP old tables + dead storage/* + docs cleanup   ← last, once nothing references them
```

**Hard ordering:** 1→2→3 are strictly sequential (each builds on the prior's tables/functions).
9 is strictly last. 4, 5, 6 all depend on 1–3 but are **independent of each other** and could be
built in parallel; 7–8 depend on 5 (read API) existing.

**Deliberately additive-then-subtractive:** old asset tables/code survive steps 1–8 so every
intermediate state still builds. Only step 9 deletes them — after a repo-wide grep proves no
live reader remains. This is what keeps "build/test green after each step" true.

## Parallel vs. sequential

- **Sequential spine:** 1 → 2 → 3, and 9 last.
- **Parallelizable after 3:** backend 4/5/6 are separable; frontend 7 needs 5's API shape frozen.
- **Recommended single-threaded order** (lowest context-switch cost, matches SPEC sequence):
  1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9. Only fan out to sessions if the user asks.

## Risks & mitigation

| Risk | Mitigation |
|---|---|
| **Scope-safety regression** — `http_request` stops refusing out-of-scope hosts after rewire | Keep `scope.py` `ScopePolicy` untouched; only change its row source. Add a test asserting an out-of-scope host is refused when scope comes from `asm_targets`, run it in step 4 before anything else lands. (CLAUDE.md §4: manually confirm too.) |
| **Dropping a table a live reader still uses** | Step 9 only; precede every drop with `grep -rn <table>` across repo. Explicit substep for `task_scope` (resolved Q4). |
| **Engine control-flow drift** — CLAUDE.md §3 marks the planner/worker loop load-bearing | Step 6 only *adds* a read (top exposures → seed intents) + a writeback; do not alter the wake/claim/deadline machinery. Prompts relabeled, not restructured. |
| **`schema.sql` not idempotent** after edits | Keep every DDL `IF NOT EXISTS` / `DO $$`-guarded; verify by restarting twice. |
| **Frontend tests give false confidence** | Resolved Q3: gate is `npm run build`, not `node --test`. Don't claim the `.test.ts` files run. |
| **ASM scan depends on recon skills that need the live stack** | `prescan.py` unit-tested against a stubbed scanner; real recon exercised only in the Juice Shop smoke run. Scanner failure must degrade to an empty/partial snapshot, never crash task start. |

## Verification checkpoints

- **After 1:** `docker compose build dream` + restart migrates clean twice (idempotency); backend suite green.
- **After 2:** `test_asm.py` exposure CRUD + scoring-bounds pass.
- **After 3:** prescan unit test (stub target) writes exposures + a snapshot + a drift row.
- **After 4:** scope-safety test — out-of-scope host refused from `asm_targets`. **Gate: do not proceed if this fails.**
- **After 5:** `test_overview.py` / `test_system_ui_api.py` adjusted + green; `GET /…/exposures` returns rows.
- **After 6:** `test_exploration.py` + loop test green; **one Juice Shop smoke run** shows the closed loop.
- **After 7–8:** `npm run build` passes; sidebar + campaign tabs render; no Coverage tab.
- **After 9:** full backend suite green; `grep -rniE 'asset|compan|coverage|weaver|scopeweaver'` finds nothing in code/routes/UI labels (historical `docs/` excepted).

## Out of plan (deferred — see SPEC Out of Scope)

External reNgine toolchain, multi-target ASM, full node-kind schema migration, scheduled scans,
a new coverage metric. Not planned for V1.
