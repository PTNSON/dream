import type { GraphEdge, GraphNode } from "./task-graph";
import dagre from "@dagrejs/dagre";

export type ExplorationViewEdge = GraphEdge & { taskContext?: boolean };

/** Source-first causal layers; Dagre supplies crossing order, never sink-push hints. */
export function explorationLayout(nodes: GraphNode[], edges: GraphEdge[]) {
  const positions = new Map<string, { x: number; y: number }>();
  if (!nodes.length) return positions;
  const ids = new Set(nodes.map((n) => n.id));
  const outgoing = new Map<string, string[]>();
  for (const edge of edges) {
    if (!ids.has(edge.src) || !ids.has(edge.dst) || edge.src === edge.dst)
      continue;
    outgoing.set(edge.src, [...(outgoing.get(edge.src) ?? []), edge.dst]);
  }
  const dag = new dagre.graphlib.Graph();
  dag.setGraph({ rankdir: "LR", nodesep: 32, ranksep: 100 });
  dag.setDefaultEdgeLabel(() => ({}));
  nodes.forEach((n) => dag.setNode(n.id, { width: 252, height: 140 }));
  const visited = new Set<string>(),
    visiting = new Set<string>();
  const visit = (id: string) => {
    visiting.add(id);
    for (const next of outgoing.get(id) ?? []) {
      if (visiting.has(next)) continue; // Back-links remain drawn, not used to rank.
      dag.setEdge(id, next);
      if (!visited.has(next)) visit(next);
    }
    visiting.delete(id);
    visited.add(id);
  };
  for (const node of nodes) if (!visited.has(node.id)) visit(node.id);
  const ranks = new Map(nodes.map((n) => [n.id, 0]));
  for (const id of dagre.graphlib.alg.topsort(dag)) {
    for (const next of dag.successors(id) ?? [])
      ranks.set(next, Math.max(ranks.get(next) ?? 0, ranks.get(id)! + 1));
  }
  dagre.layout(dag);
  const layers: string[][] = [];
  for (const node of nodes) (layers[ranks.get(node.id)!] ??= []).push(node.id);
  const rows = Math.min(12, Math.max(...layers.map((layer) => layer.length)));
  let left = 28;
  for (const layer of layers) {
    layer.sort((a, b) => dag.node(a).y - dag.node(b).y);
    const columns = Math.ceil(layer.length / rows);
    // Broad sibling sets wrap into adjacent columns instead of a 10,000px tower.
    for (let col = 0; col < columns; col++) {
      const slice = layer.slice(col * rows, (col + 1) * rows);
      const top = 28 + (rows - slice.length) * 86;
      slice.forEach((id, row) =>
        positions.set(id, { x: left + col * 352, y: top + row * 172 }),
      );
    }
    left += columns * 352;
  }
  return positions;
}

/** View-only contraction of recorded covers relations; raw records stay inspectable. */
export function foldExploration(
  nodes: GraphNode[],
  edges: GraphEdge[],
  complete: boolean,
  folded = true,
) {
  const members = new Map<string, GraphNode[]>();
  const visibleEdges = edges.filter((edge) => edge.rel !== "covers");
  if (!complete || !folded)
    return { nodes, edges: visibleEdges, members, folded: 0 };
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const owner = new Map<string, string>();
  for (const edge of edges) {
    const digest = byId.get(edge.src),
      member = byId.get(edge.dst);
    if (
      edge.rel === "covers" &&
      digest?.kind === "digest" &&
      digest.state === "active" &&
      member &&
      (member.kind === "fact" ||
        (member.kind === "intent" &&
          ["done", "exhausted", "blocked", "stopped"].includes(member.state)))
    ) {
      owner.set(member.id, digest.id);
    }
  }
  for (const [id, digest] of owner) {
    const list = members.get(digest) ?? [];
    list.push(byId.get(id)!);
    members.set(digest, list);
  }
  const visibleNodes = nodes.filter(
    (node) =>
      !owner.has(node.id) &&
      (node.kind !== "digest" || node.state === "active"),
  );
  const ids = new Set(visibleNodes.map((node) => node.id));
  const unique = new Map<string, GraphEdge>();
  for (const edge of visibleEdges) {
    const src = owner.get(edge.src) ?? edge.src,
      dst = owner.get(edge.dst) ?? edge.dst;
    if (src !== dst && ids.has(src) && ids.has(dst))
      unique.set(JSON.stringify([src, dst, edge.rel]), { ...edge, src, dst });
  }
  // Folding can turn distinct production/dependency links into redundant reverses.
  const outputs = new Set(
    [...unique.values()]
      .filter((e) => e.rel === "yields")
      .map((e) => JSON.stringify([e.src, e.dst])),
  );
  return {
    nodes: visibleNodes,
    edges: [...unique.values()].filter(
      (e) =>
        e.rel !== "derived_from" ||
        !outputs.has(JSON.stringify([e.dst, e.src])),
    ),
    members,
    folded: owner.size,
  };
}

/** Task membership is a structural relation, separate from recorded reasoning. */
export function explorationView(
  nodes: GraphNode[],
  recorded: GraphEdge[],
  complete: boolean,
  context = true,
) {
  const edges: ExplorationViewEdge[] = [...recorded];
  const root = nodes.find((n) => n.kind === "begin");
  if (!root || !complete || !context)
    return { nodes, edges, recorded: recorded.length, context: 0 };
  const incoming = new Set(
    recorded.filter((e) => e.rel !== "proves").map((e) => e.dst),
  );
  const rootChildren = new Set(
    recorded.filter((e) => e.src === root.id).map((e) => e.dst),
  );
  for (const node of nodes) {
    if (
      node.id === root.id ||
      node.kind === "begin" ||
      rootChildren.has(node.id)
    )
      continue;
    if (node.kind === "goal" || node.kind === "hint" || !incoming.has(node.id))
      edges.push({
        src: root.id,
        dst: node.id,
        rel: "task_context",
        taskContext: true,
      });
  }
  return {
    nodes,
    edges,
    recorded: recorded.length,
    context: edges.length - recorded.length,
  };
}
