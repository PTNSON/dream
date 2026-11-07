import type { GraphEdge, GraphNode } from "./task-graph";

export type AssetGroup = {
  id: string;
  parent: string;
  kind: string;
  hidden: GraphNode[];
};
export function coverageLabel(node: GraphNode) {
  try {
    const url = new URL(node.label ?? node.canonical_key ?? "");
    if (node.type === "endpoint") return decodeURIComponent(url.pathname);
    if (node.type === "service")
      return `:${url.port || (url.protocol === "https:" ? "443" : "80")} · ${url.protocol.replace(":", "").toUpperCase()}`;
  } catch {
    /* Domain/IP keys are already labels. */
  }
  return node.label ?? node.canonical_key ?? node.id;
}

/** Task asset edges are parent -> child. Folding is a presentation-only group. */
export function visibleCoverage(
  nodes: GraphNode[],
  edges: GraphEdge[],
  expanded: Record<string, number>,
  batch = 20,
) {
  const byId = new Map(nodes.map((n) => [n.id, n])),
    children = new Map<string, GraphNode[]>(),
    incoming = new Set<string>();
  for (const edge of edges) {
    const child = byId.get(edge.dst);
    if (!child || !byId.has(edge.src)) continue;
    incoming.add(edge.dst);
    const list = children.get(edge.src) ?? [];
    if (!list.some((n) => n.id === child.id)) list.push(child);
    children.set(edge.src, list);
  }
  const visible = new Set<string>(),
    groups: AssetGroup[] = [],
    blocked = new Set<string>();
  const queue = nodes.filter((n) => !incoming.has(n.id)).map((n) => n.id);
  function suppress(id: string) {
    const stack = [id];
    while (stack.length) {
      const current = stack.pop()!;
      if (blocked.has(current)) continue;
      blocked.add(current);
      for (const n of children.get(current) ?? []) stack.push(n.id);
    }
  }
  function walk() {
    for (let i = 0; i < queue.length; i++) {
      const parent = queue[i];
      if (visible.has(parent)) continue;
      visible.add(parent);
      const kinds = new Map<string, GraphNode[]>();
      for (const child of children.get(parent) ?? []) {
        const kind = child.type ?? "asset";
        const list = kinds.get(kind) ?? [];
        list.push(child);
        kinds.set(kind, list);
      }
      for (const [kind, list] of kinds) {
        list.sort(
          (a, b) =>
            Number(!!b.tested) - Number(!!a.tested) ||
            (a.label ?? "").localeCompare(b.label ?? ""),
        );
        const groupId = `fold:${parent}:${kind}`,
          limit = expanded[groupId] ?? batch;
        queue.push(...list.slice(0, limit).map((n) => n.id));
        const hidden = list.slice(limit);
        hidden.forEach((n) => suppress(n.id));
        if (hidden.length) groups.push({ id: groupId, parent, kind, hidden });
      }
    }
  }
  walk();
  // Keep disconnected/cyclic components reachable without expanding folded subtrees.
  for (const node of nodes)
    if (!visible.has(node.id) && !blocked.has(node.id)) {
      queue.length = 0;
      queue.push(node.id);
      walk();
    }
  const folded = groups
    .map((g) => ({ ...g, hidden: g.hidden.filter((n) => !visible.has(n.id)) }))
    .filter((g) => g.hidden.length);
  return {
    nodes: nodes.filter((n) => visible.has(n.id)),
    edges: edges.filter((e) => visible.has(e.src) && visible.has(e.dst)),
    groups: folded,
  };
}
