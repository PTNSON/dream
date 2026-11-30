import type { GraphEdge, GraphNode } from "./task-graph";

export type ExplorationViewEdge = GraphEdge & { taskContext?: boolean };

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
