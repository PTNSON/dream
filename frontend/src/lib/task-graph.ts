import type { Node } from "./task-types";

export type GraphNode = Node & {
  priority?: number;
  type?: string;
  canonical_key?: string;
  company_id?: string | number | null;
  company_name?: string | null;
  inherited?: boolean;
  direct?: boolean;
  context_only?: boolean;
  in_scope?: boolean;
  tested?: boolean;
  coverage_eligible?: boolean;
  intent_count?: number;
  fact_count?: number;
  finding_count?: number;
  updated_at?: string;
  owner?: string;
};
export type GraphEdge = { src: string; dst: string; rel: string };
export type GraphPage = {
  nodes: GraphNode[];
  edge_nodes: GraphNode[];
  edges: GraphEdge[];
  total_nodes: number;
  total_edges: number;
  snapshot_at: string;
  coverage?: { in_scope: number; tested: number; pct: number };
  page: {
    nodes: { has_more: boolean; next_after_id: string | null };
    edges: { has_more: boolean; next_cursor: string | null };
  };
};
export type GraphData = GraphPage & { complete: boolean };

// Node and edge pages have separate cursors. Supplemental endpoints are real
// nodes and must be merged even if their primary page has not been visited.
export async function readTaskGraph(
  read: (query: string) => Promise<GraphPage>,
  maxPages = 4,
): Promise<GraphData> {
  const nodes = new Map<string, GraphNode>();
  const edges = new Map<string, GraphEdge>();
  let after = "0",
    cursor: string | null = null;
  let latest!: GraphPage;
  for (let index = 0; index < maxPages; index++) {
    const query = new URLSearchParams({
      node_limit: "500",
      edge_limit: "500",
      after_id: after,
    });
    if (cursor) query.set("edge_cursor", cursor);
    latest = await read(query.toString());
    for (const node of [...latest.edge_nodes, ...latest.nodes])
      nodes.set(node.id, node);
    for (const edge of latest.edges)
      edges.set(JSON.stringify([edge.src, edge.dst, edge.rel]), edge);
    if (!latest.page.nodes.has_more && !latest.page.edges.has_more) break;
    // When a cursor is exhausted, retain its last position rather than restarting.
    after = latest.page.nodes.next_after_id ?? latest.nodes.at(-1)?.id ?? after;
    cursor = latest.page.edges.next_cursor ?? cursor;
  }
  return {
    ...latest,
    nodes: [...nodes.values()],
    edge_nodes: [],
    edges: [...edges.values()],
    complete: !latest.page.nodes.has_more && !latest.page.edges.has_more,
  };
}
