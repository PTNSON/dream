import assert from "node:assert/strict";
import { test } from "node:test";
import {
  explorationView,
  foldExploration,
  explorationLayout,
} from "../src/lib/task-exploration";
import type { GraphNode, GraphEdge } from "../src/lib/task-graph";
const nodes: GraphNode[] = [
  { id: "1", kind: "begin", state: "open" },
  { id: "2", kind: "hint", state: "active" },
  { id: "3", kind: "goal", state: "met" },
  { id: "4", kind: "intent", state: "exhausted" },
  { id: "5", kind: "finding", state: "confirmed" },
  { id: "6", kind: "fact", state: "confirmed" },
];
const edges: GraphEdge[] = [
  { src: "4", dst: "5", rel: "yields" },
  { src: "4", dst: "6", rel: "yields" },
  { src: "5", dst: "3", rel: "proves" },
];

test("source-first layout keeps input hints near the start and handles cycles", () => {
  const records: GraphNode[] = [
    { id: "1", kind: "begin", state: "open" },
    { id: "2", kind: "hint", state: "active" },
    ...["3", "4", "5"].map((id) => ({ id, kind: "intent", state: "done" })),
  ];
  const links: GraphEdge[] = [
    ["1", "2"],
    ["1", "3"],
    ["3", "4"],
    ["4", "5"],
    ["5", "3"],
  ].map(([src, dst]) => ({ src, dst, rel: "derived_from" }));
  const layout = explorationLayout(records, links);
  assert.equal(layout.size, 5);
  assert.equal(layout.get("2")!.x, layout.get("3")!.x);
  assert.ok(layout.get("1")!.x < layout.get("3")!.x);
  assert.ok(layout.get("3")!.x < layout.get("4")!.x);
  assert.ok(layout.get("4")!.x < layout.get("5")!.x);
  assert.deepEqual(explorationLayout(records, links), layout);
});

test("wide sibling sets wrap without overlapping or making a tall tower", () => {
  const records: GraphNode[] = [
    { id: "1", kind: "begin", state: "open" },
    ...Array.from({ length: 36 }, (_, i) => ({
      id: String(i + 2),
      kind: "intent",
      state: "open",
    })),
  ];
  const layout = explorationLayout(
    records,
    records.slice(1).map((n) => ({ src: "1", dst: n.id, rel: "spawns" })),
  );
  const positions = [...layout.values()];
  assert.equal(
    new Set(positions.map((p) => `${p.x},${p.y}`)).size,
    records.length,
  );
  assert.ok(Math.max(...positions.map((p) => p.y)) <= 28 + 11 * 172);
  assert.ok(
    [...layout]
      .filter(([id]) => id !== "1")
      .every(([, p]) => p.x > layout.get("1")!.x),
  );
  assert.equal(explorationLayout([], []).size, 0);
});

test("reopened or running work remains visible even if its old intent was covered", () => {
  for (const state of ["open", "running"]) {
    const records: GraphNode[] = [
      { id: "1", kind: "intent", state },
      { id: "2", kind: "digest", state: "active" },
    ];
    assert.equal(
      foldExploration(records, [{ src: "2", dst: "1", rel: "covers" }], true)
        .nodes.length,
      2,
    );
  }
});

test("digest projection groups saved members and preserves findings and original records", () => {
  const records: GraphNode[] = [
    ...nodes,
    { id: "7", kind: "digest", state: "active" },
  ];
  const saved: GraphEdge[] = [
    ...edges,
    { src: "7", dst: "4", rel: "covers" },
    { src: "7", dst: "6", rel: "covers" },
    { src: "6", dst: "4", rel: "derived_from" },
    { src: "6", dst: "5", rel: "derived_from" },
  ];
  const before = JSON.stringify([records, saved]);
  const result = foldExploration(records, saved, true);
  assert.deepEqual(
    result.nodes.map((n) => n.id),
    ["1", "2", "3", "5", "7"],
  );
  assert.equal(result.folded, 2);
  assert.deepEqual(
    result.members.get("7")?.map((n) => n.id),
    ["4", "6"],
  );
  assert.equal(
    result.edges.filter((e) => e.src === "7" && e.dst === "5").length,
    2,
  );
  assert.ok(
    result.edges.some(
      (e) => e.src === "5" && e.dst === "3" && e.rel === "proves",
    ),
  );
  assert.ok(result.edges.every((e) => e.src !== e.dst && e.rel !== "covers"));
  assert.equal(JSON.stringify([records, saved]), before);
});

test("folding deduplicates projected edges and removes redundant reverse dependencies", () => {
  const records: GraphNode[] = [
    ...nodes,
    { id: "7", kind: "digest", state: "active" },
  ];
  const saved: GraphEdge[] = [
    ...edges,
    { src: "7", dst: "4", rel: "covers" },
    { src: "7", dst: "6", rel: "covers" },
    { src: "6", dst: "5", rel: "yields" },
    { src: "5", dst: "6", rel: "derived_from" },
  ];
  const result = foldExploration(records, saved, true);
  assert.equal(
    result.edges.filter(
      (e) => e.src === "7" && e.dst === "5" && e.rel === "yields",
    ).length,
    1,
  );
  assert.ok(
    !result.edges.some(
      (e) => e.src === "5" && e.dst === "7" && e.rel === "derived_from",
    ),
  );
});

test("partial and expanded graphs retain original nodes without drawing covers as evidence", () => {
  const records: GraphNode[] = [
    ...nodes,
    { id: "7", kind: "digest", state: "active" },
  ];
  const saved: GraphEdge[] = [...edges, { src: "7", dst: "4", rel: "covers" }];
  for (const result of [
    foldExploration(records, saved, false),
    foldExploration(records, saved, true, false),
  ]) {
    assert.equal(result.folded, 0);
    assert.deepEqual(result.nodes, records);
    assert.deepEqual(result.edges, edges);
  }
});
test("task context joins unlinked inputs without inventing recorded evidence or intent parents", () => {
  const result = explorationView(nodes, edges, true);
  assert.equal(result.recorded, 3);
  assert.equal(result.context, 3);
  assert.deepEqual(
    result.edges.filter((e) => e.taskContext).map((e) => [e.src, e.dst]),
    [
      ["1", "2"],
      ["1", "3"],
      ["1", "4"],
    ],
  );
  assert.deepEqual(
    result.edges.filter((e) => !e.taskContext),
    edges,
  );
  assert.equal(edges.length, 3);
  const reached = new Set(["1"]);
  for (let i = 0; i < nodes.length; i++)
    for (const edge of result.edges)
      if (reached.has(edge.src)) reached.add(edge.dst);
  assert.equal(reached.size, nodes.length);
});
test("partial graph pages and recorded-only mode never infer missing parents", () => {
  assert.equal(explorationView(nodes, edges, false).context, 0);
  assert.deepEqual(explorationView(nodes, edges, true, false).edges, edges);
  assert.equal(
    explorationView(
      nodes.filter((n) => n.kind !== "begin"),
      edges,
      true,
    ).context,
    0,
  );
});
test("existing root lineage is retained once rather than doubled by context", () => {
  const saved = [...edges, { src: "1", dst: "4", rel: "spawns" }];
  const result = explorationView(nodes, saved, true);
  assert.equal(
    result.edges.filter((e) => e.src === "1" && e.dst === "4").length,
    1,
  );
  assert.equal(
    result.edges.find((e) => e.src === "1" && e.dst === "4")?.taskContext,
    undefined,
  );
});
