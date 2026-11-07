# Exploration graph UI polish — 2026-11-06

Scope: existing software workspace, Exploration paths and its node inspector only.
Read Weaver's `web/src/components/exploration-graph.tsx` and graph tab. Both projects
already use React Flow; Weaver's useful differences are presentation-time digest
contraction, source-first causal layers and position preservation. No UI library
replacement or additional application dependency was necessary.

## Changes

- Active Digest groups contract only covered facts and finished intents. Findings,
  goals, reopened/running work stay visible. Original graph records remain intact.
  Partial graph pages do not contract missing history. Unchecking “Group completed
  history” restores all loaded nodes.
- Recorded covers relations define the projection. Parallel projected relations
  deduplicate, internal group edges disappear, and inverse dependencies redundant
  with yields are omitted from the view. The backend graph is unchanged. Dashed
  task-context membership remains independently switchable.
- The layout uses Dagre ordering with source-first, cycle-safe causal layers.
  Broad sibling layers wrap into bounded columns, avoiding the tall narrow tower
  produced by sink-first ranking. All saved edges remain available to draw even
  when back-links are excluded from ranking.
- Toolbar/legend sit outside the canvas. Native React Flow controls/minimap remain;
  Arrange and Fit view are explicit. Refresh preserves dragged positions. Cards use
  the existing Phosphor icons, crisp status marks and compact typography.
- Radix sheet headings identify kind/ID instead of using a whole paragraph. Digest
  details list original members, each inspectable. Digest body and original JSON
  remain accessible. Expanded graph supports Escape; inspector Escape does not
  collapse an expanded graph behind it.

## Verification

- Task #5: 128 original nodes, 49 grouped records, 79 visible nodes by default.
  Original findings and backend records remain unchanged.
- TypeScript passes; 12 graph/projection/pagination tests pass. Tests cover cycles,
  source-first hints, bounded sibling rows, no mutation, grouping/deduplication,
  partial/expanded graphs, preservation of active work and task-context semantics.
- Playwright against the real local API verifies drag, refresh position retention,
  Arrange/Fit, group/context toggles, group-member details, keyboard Enter/Escape,
  expanded graph and automatic initial fit. Fresh verification has no page errors.
- At 1440/1024/768/390, controls remain available with no horizontal page overflow.
  Empty/offline states were tested with temporary browser-only routes, then removed.
  The browser is restored to real task #5 graph data.
- Preview: parent workspace `.playwright-mcp/exploration-preview-v9.png`.

Backend, engine scheduling, task state and agent execution were not changed by this
UI pass. No model call, task start/resume, target probe or benchmark was performed.
No backend suite or production image rebuild was needed for this UI-only pass.
