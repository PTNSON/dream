import type { GraphEdge, GraphNode } from "./task-graph";
import type { AssetGroup } from "./task-coverage";

/** Order of asset types from the centre outwards; also the tie-break when a node has two parents. */
const TYPE_RANK: Record<string, number> = {
  scope_root: 0,
  company: 1,
  root_domain: 2,
  subdomain: 3,
  service: 4,
  endpoint: 5,
  ip: 6, // an IP parent is secondary to the domain branch
};
const rank = (type?: string) => TYPE_RANK[type ?? ""] ?? 7;

export const RING_GAP = 160;
export const MIN_ARC = 34;

export type RadialItem = { id: string; type: string; label: string; fold?: AssetGroup; record?: GraphNode };
export type RadialLayout = {
  positions: Map<string, { x: number; y: number; depth: number; angle: number }>;
  /** Primary parent → child links that form the tree. */
  tree: GraphEdge[];
  /** Extra parent links not used by the tree (e.g. ip → service). */
  cross: GraphEdge[];
  rings: { depth: number; radius: number; type: string }[];
};

/**
 * Adds a task-root node and one node per company, so every asset hangs off a visible
 * parent: company assets without an in-company parent attach to their company, other
 * parentless assets attach to the root.
 */
export function withConnectors(taskId: string, assets: GraphNode[], edges: GraphEdge[]) {
  const byId = new Map(assets.map((a) => [a.id, a]));
  const incoming = new Set(edges.map((e) => e.dst));
  const companyIds = [...new Set(assets.map((a) => a.company_id).filter((v): v is string | number => v !== null && v !== undefined))];
  const companyNames = new Map(assets.filter((a) => a.company_id && a.company_name).map((a) => [String(a.company_id), a.company_name!]));
  const root = `scope-root:${taskId}`;
  const nodes: GraphNode[] = [{ id: root, kind: "asset", state: "context", type: "scope_root", label: "Task scope", in_scope: false, context_only: true }];
  const links: GraphEdge[] = [];
  for (const companyId of companyIds) {
    const company = `company:${companyId}`;
    nodes.push({
      id: company,
      kind: "asset",
      state: "context",
      type: "company",
      label: companyNames.get(String(companyId)) ?? `Company #${companyId}`,
      in_scope: false,
      context_only: true,
    });
    links.push({ src: root, dst: company, rel: "contains" });
  }
  for (const asset of assets) {
    const parentInCompany = edges.some((e) => e.dst === asset.id && byId.get(e.src)?.company_id === asset.company_id);
    if (asset.company_id && !parentInCompany) links.push({ src: `company:${asset.company_id}`, dst: asset.id, rel: "owns" });
    else if (!asset.company_id && !incoming.has(asset.id)) links.push({ src: root, dst: asset.id, rel: "contains" });
  }
  return { root, nodes: [...nodes, ...assets], edges: [...links, ...edges] };
}

/**
 * Radial tidy tree. Depth = shortest distance from the root; each node keeps one
 * primary parent (closest to the root, domain branch before IP). A subtree's angular
 * span is proportional to its leaf count, so the layout is deterministic and stable.
 */
export function radialLayout(items: RadialItem[], edges: GraphEdge[], root: string): RadialLayout {
  const byId = new Map(items.map((i) => [i.id, i]));
  const valid = edges.filter((e) => byId.has(e.src) && byId.has(e.dst) && e.src !== e.dst);
  const out = new Map<string, string[]>();
  const parents = new Map<string, string[]>();
  for (const e of valid) {
    out.set(e.src, [...(out.get(e.src) ?? []), e.dst]);
    parents.set(e.dst, [...(parents.get(e.dst) ?? []), e.src]);
  }

  // BFS distance from the root, used only as a tie-break between parents of the same type.
  const hops = new Map<string, number>([[root, 0]]);
  const queue = [root];
  for (let i = 0; i < queue.length; i++)
    for (const next of out.get(queue[i]) ?? [])
      if (!hops.has(next)) {
        hops.set(next, hops.get(queue[i])! + 1);
        queue.push(next);
      }

  // Primary parent: domain branch before IP (type rank), then closest to root, then label.
  // A parent that would close a cycle is skipped.
  const primary = new Map<string, string>();
  const createsCycle = (child: string, parent: string) => {
    for (let at: string | undefined = parent; at; at = primary.get(at)) if (at === child) return true;
    return false;
  };
  for (const item of items) {
    if (item.id === root) continue;
    const candidates = [...new Set(parents.get(item.id) ?? [])].sort(
      (a, b) =>
        rank(byId.get(a)!.type) - rank(byId.get(b)!.type) ||
        (hops.get(a) ?? Infinity) - (hops.get(b) ?? Infinity) ||
        byId.get(a)!.label.localeCompare(byId.get(b)!.label),
    );
    const chosen = candidates.find((p) => !createsCycle(item.id, p));
    primary.set(item.id, chosen ?? root);
  }

  // Tree depth from the root; anything the tree cannot reach is re-attached to the root.
  const depth = new Map<string, number>();
  const children = new Map<string, string[]>();
  const rebuild = () => {
    children.clear();
    for (const [child, parent] of primary) children.set(parent, [...(children.get(parent) ?? []), child]);
    depth.clear();
    depth.set(root, 0);
    const walk = [root];
    for (let i = 0; i < walk.length; i++)
      for (const k of children.get(walk[i]) ?? []) {
        depth.set(k, depth.get(walk[i])! + 1);
        walk.push(k);
      }
  };
  rebuild();
  const orphans = items.filter((i) => !depth.has(i.id)).map((i) => i.id);
  if (orphans.length) {
    for (const id of orphans) if (!depth.has(primary.get(id) ?? "")) primary.set(id, root);
    rebuild();
  }
  for (const list of children.values())
    list.sort((a, b) => rank(byId.get(a)!.type) - rank(byId.get(b)!.type) || byId.get(a)!.label.localeCompare(byId.get(b)!.label) || a.localeCompare(b));

  // Leaf weights, deepest first.
  const weight = new Map<string, number>();
  const byDepth = [...items].sort((a, b) => (depth.get(b.id) ?? 0) - (depth.get(a.id) ?? 0));
  for (const item of byDepth) {
    const kids = children.get(item.id) ?? [];
    weight.set(item.id, kids.length ? kids.reduce((sum, k) => sum + (weight.get(k) ?? 1), 0) : 1);
  }

  // Ring radii: fixed gap, widened when a ring is crowded.
  const counts = new Map<string, number>();
  const typesAt = new Map<number, Map<string, number>>();
  let maxDepth = 0;
  for (const item of items) {
    const d = depth.get(item.id) ?? 0;
    maxDepth = Math.max(maxDepth, d);
    counts.set(String(d), (counts.get(String(d)) ?? 0) + 1);
    const types = typesAt.get(d) ?? new Map<string, number>();
    types.set(item.type, (types.get(item.type) ?? 0) + 1);
    typesAt.set(d, types);
  }
  const radius = [0];
  for (let d = 1; d <= maxDepth; d++)
    radius[d] = Math.max(radius[d - 1] + RING_GAP, ((counts.get(String(d)) ?? 0) * MIN_ARC) / (2 * Math.PI));

  const positions: RadialLayout["positions"] = new Map();
  const place = (id: string, from: number, to: number) => {
    const d = depth.get(id) ?? 0;
    const angle = d === 0 ? 0 : (from + to) / 2;
    positions.set(id, { x: radius[d] * Math.cos(angle), y: radius[d] * Math.sin(angle), depth: d, angle });
    const kids = children.get(id) ?? [];
    const total = kids.reduce((sum, k) => sum + (weight.get(k) ?? 1), 0);
    let cursor = from;
    for (const k of kids) {
      const span = ((to - from) * (weight.get(k) ?? 1)) / total;
      place(k, cursor, cursor + span);
      cursor += span;
    }
  };
  const start = -Math.PI / 2; // first branch at 12 o'clock
  if (byId.has(root)) place(root, start, start + 2 * Math.PI);

  const tree: GraphEdge[] = [];
  const cross: GraphEdge[] = [];
  for (const [child, parent] of primary) tree.push({ src: parent, dst: child, rel: "contains" });
  const treeKeys = new Set(tree.map((e) => `${e.src}>${e.dst}`));
  for (const e of valid) if (!treeKeys.has(`${e.src}>${e.dst}`)) cross.push(e);

  const rings = radius.slice(1).map((r, i) => {
    const types = [...(typesAt.get(i + 1) ?? new Map()).entries()].sort((a, b) => b[1] - a[1]);
    return { depth: i + 1, radius: r, type: types[0]?.[0] ?? "asset" };
  });
  return { positions, tree, cross, rings };
}
