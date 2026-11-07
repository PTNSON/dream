import assert from "node:assert/strict";
import { test } from "node:test";
import { coverageLabel, visibleCoverage } from "../src/lib/task-coverage";
import type { GraphNode } from "../src/lib/task-graph";

const asset = (id: string, type = "endpoint", tested = false): GraphNode => ({
  id,
  type,
  kind: "asset",
  state: "",
  label: `Asset ${id}`,
  tested,
});
test("coverage follows parent-to-child edges and folds large groups, prioritizing tested assets", () => {
  const nodes = [
    asset("root", "service"),
    ...Array.from({ length: 26 }, (_, i) =>
      asset(String(i), "endpoint", i === 25),
    ),
  ];
  const edges = nodes
    .slice(1)
    .map((n) => ({ src: "root", dst: n.id, rel: "contains" }));
  const view = visibleCoverage(nodes, edges, {});
  assert.equal(view.nodes.length, 21);
  assert.equal(view.groups.length, 1);
  assert.equal(view.groups[0].hidden.length, 6);
  assert.ok(view.nodes.some((n) => n.id === "25"));
  assert.equal(view.groups[0].parent, "root");
  const expanded = visibleCoverage(nodes, edges, { [view.groups[0].id]: 40 });
  assert.equal(expanded.nodes.length, 27);
  assert.equal(expanded.groups.length, 0);
  assert.equal(expanded.edges.length, 26);
});
test("folded subtrees stay hidden while disconnected and cyclic components remain reachable", () => {
  const nodes = [
    asset("root", "service"),
    asset("a"),
    asset("b"),
    asset("nested"),
    asset("isolated", "ip"),
    asset("cycle1"),
    asset("cycle2"),
  ];
  const edges = [
    { src: "root", dst: "a", rel: "contains" },
    { src: "root", dst: "b", rel: "contains" },
    { src: "b", dst: "nested", rel: "contains" },
    { src: "cycle1", dst: "cycle2", rel: "contains" },
    { src: "cycle2", dst: "cycle1", rel: "contains" },
  ];
  const view = visibleCoverage(nodes, edges, {}, 1);
  assert.ok(!view.nodes.some((n) => n.id === "b" || n.id === "nested"));
  assert.ok(
    ["root", "a", "isolated", "cycle1", "cycle2"].every((id) =>
      view.nodes.some((n) => n.id === id),
    ),
  );
});
test("coverage labels use endpoint paths and short service ports without losing inspector URLs", () => {
  const endpoint = {
    ...asset("1"),
    label: "http://127.0.0.1:8890/api/projects/{project_id}",
  };
  assert.equal(coverageLabel(endpoint), "/api/projects/{project_id}");
  assert.equal(
    coverageLabel({ ...asset("2", "service"), label: "https://fixture.test/" }),
    ":443 · HTTPS",
  );
  assert.equal(
    endpoint.label,
    "http://127.0.0.1:8890/api/projects/{project_id}",
  );
});
