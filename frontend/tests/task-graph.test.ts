import assert from "node:assert/strict";
import { test } from "node:test";
import { readTaskGraph, type GraphPage } from "../src/lib/task-graph";

function page(
  nodes: string[],
  edgeNodes: string[],
  edges: [string, string, string][],
  moreNodes: boolean,
  after: string,
  moreEdges: boolean,
  cursor: string,
): GraphPage {
  return {
    nodes: nodes.map((id) => ({ id, kind: "fact", state: "confirmed" })),
    edge_nodes: edgeNodes.map((id) => ({
      id,
      kind: "fact",
      state: "confirmed",
    })),
    edges: edges.map(([src, dst, rel]) => ({ src, dst, rel })),
    total_nodes: 4,
    total_edges: 2,
    snapshot_at: "2026-11-06",
    page: {
      nodes: { has_more: moreNodes, next_after_id: after },
      edges: { has_more: moreEdges, next_cursor: cursor },
    },
  };
}
test("graph merges supplemental endpoints and advances independent cursors", async () => {
  const queries: URLSearchParams[] = [];
  const pages = [
    page(["1"], ["4"], [["1", "4", "yields"]], true, "1", false, "edge-end"),
    page(["2", "3", "4"], [], [], false, "4", false, "edge-end"),
  ];
  const result = await readTaskGraph(async (query) => {
    queries.push(new URLSearchParams(query));
    return pages.shift()!;
  });
  assert.equal(result.complete, true);
  assert.deepEqual(
    new Set(result.nodes.map((n) => n.id)),
    new Set(["1", "2", "3", "4"]),
  );
  assert.equal(result.edges.length, 1);
  assert.equal(queries[1].get("after_id"), "1");
  assert.equal(queries[1].get("edge_cursor"), "edge-end");
});
test("edge pagination continues when primary nodes are exhausted", async () => {
  let index = 0;
  const result = await readTaskGraph(async (query) => {
    if (index++ === 0)
      return page(
        ["1", "2", "3", "4"],
        [],
        [["1", "2", "spawns"]],
        false,
        "4",
        true,
        "next-edge",
      );
    assert.equal(new URLSearchParams(query).get("after_id"), "4");
    assert.equal(new URLSearchParams(query).get("edge_cursor"), "next-edge");
    return page(
      [],
      ["2", "3"],
      [["2", "3", "yields"]],
      false,
      "4",
      false,
      "last-edge",
    );
  });
  assert.equal(result.edges.length, 2);
  assert.equal(result.complete, true);
});
test("bounded graph loading reports incomplete data instead of claiming full coverage", async () => {
  const result = await readTaskGraph(
    async () => page(["1"], [], [], true, "1", false, "last-edge"),
    1,
  );
  assert.equal(result.complete, false);
  assert.equal(result.total_nodes, 4);
  assert.equal(result.nodes.length, 1);
});
