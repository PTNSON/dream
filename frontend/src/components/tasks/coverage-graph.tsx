"use client";

import { memo, useCallback, useEffect, useMemo, useState, type CSSProperties } from "react";
import {
  Background, Controls, Handle, MiniMap, Position, ReactFlow, useEdgesState, useNodesState, useStore,
  type Edge as FlowEdge, type Node as FlowNode, type NodeProps, type ReactFlowInstance,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Building2, Globe, Link2, Maximize2, Minimize2, Network, Radio, RefreshCw, Scan, Server, Sparkles } from "lucide-react";
import { Button, Card, Dialog, Empty, ErrorText } from "@/components/ui";
import { coverageLabel, visibleCoverage, type AssetGroup } from "@/lib/task-coverage";
import { radialLayout, withConnectors, type RadialItem } from "@/lib/asset-radial";
import type { GraphNode } from "@/lib/task-graph";
import { cn } from "@/lib/utils";
import { nodeColors, useTaskGraph } from "./graph-shared";
import { Inspector } from "./inspector";

const TYPES = [
  { key: "scope_root", name: "Task scope", Icon: Globe, size: 46 },
  { key: "company", name: "Company", Icon: Building2, size: 40 },
  { key: "root_domain", name: "Root domain", Icon: Globe, size: 38 },
  { key: "subdomain", name: "Subdomain", Icon: Network, size: 30 },
  { key: "ip", name: "IP", Icon: Server, size: 28 },
  { key: "service", name: "Service", Icon: Radio, size: 26 },
  { key: "endpoint", name: "Endpoint", Icon: Link2, size: 20 },
];
const TYPE = new Map(TYPES.map((t) => [t.key, t]));
const RING_NAME: Record<string, string> = {
  company: "Companies", root_domain: "Root domains", subdomain: "Subdomains", ip: "IPs", service: "Services", endpoint: "Endpoints",
};
const isConnector = (id: string) => id.startsWith("company:") || id.startsWith("scope-root:");

// One invisible handle at the circle centre, so edges run centre to centre.
const CENTER: CSSProperties = {
  left: "50%", top: "50%", transform: "translate(-50%, -50%)", width: 1, height: 1, minWidth: 0, minHeight: 0, opacity: 0, border: 0,
};

type AssetData = { item: RadialItem; depth: number };
type RingData = { rings: { radius: number; type: string }[]; half: number };
type AssetCard = FlowNode<AssetData, "asset">;
type RingCard = FlowNode<RingData, "rings">;
type AnyCard = AssetCard | RingCard;

function AssetNode({ data, selected }: NodeProps<AssetCard>) {
  const zoom = useStore((s) => s.transform[2]);
  const { item, depth } = data;
  const meta = TYPE.get(item.type);
  const size = item.fold ? 26 : (meta?.size ?? 24);
  const Icon = meta?.Icon ?? Sparkles;
  const n = item.record;
  const connector = isConnector(item.id);
  const tested = !connector && !item.fold && Boolean(n?.tested);
  const inScope = !connector && !item.fold && Boolean(n?.in_scope);
  const showLabel = depth <= 2 || zoom >= 0.9 || selected || Boolean(item.fold);
  const color = nodeColors[item.type] ?? "#64748b";
  return (
    <div className="group relative" style={{ width: size, height: size }} title={item.label}>
      <Handle type="target" position={Position.Top} style={CENTER} isConnectable={false} />
      <div
        className={cn(
          "flex h-full w-full items-center justify-center rounded-full transition-shadow",
          item.fold
            ? "border border-dashed border-slate-400 bg-white text-[10px] font-semibold text-slate-600"
            : connector || tested
              ? "text-white"
              : inScope
                ? "bg-slate-400 text-white"
                : "border border-dashed border-slate-400 bg-white text-slate-500",
          tested && "ring-2 ring-emerald-500 ring-offset-1",
          selected && "ring-2 ring-brand ring-offset-2",
        )}
        style={connector || tested ? { background: color } : undefined}
      >
        {item.fold ? item.label : <Icon style={{ width: size * 0.5, height: size * 0.5 }} />}
      </div>
      {!item.fold && (
        <span
          className={cn(
            "pointer-events-none absolute left-1/2 top-full mt-1 max-w-[180px] -translate-x-1/2 truncate whitespace-nowrap rounded bg-white/90 px-1 text-[10px] leading-4 text-slate-600",
            !showLabel && "hidden group-hover:block",
            depth <= 1 && "text-[11px] font-medium text-slate-800",
          )}
        >
          {item.label}
        </span>
      )}
      <Handle type="source" position={Position.Bottom} style={CENTER} isConnectable={false} />
    </div>
  );
}

/** Faint concentric guides, one per depth, labelled with the ring's main asset type. */
function RingsNode({ data }: NodeProps<RingCard>) {
  const { rings, half } = data;
  return (
    <svg width={half * 2} height={half * 2} className="pointer-events-none overflow-visible">
      {rings.map((ring) => (
        <g key={ring.radius}>
          <circle cx={half} cy={half} r={ring.radius} fill="none" stroke="#e2e8f0" strokeDasharray="4 6" />
          <text x={half} y={half - ring.radius - 6} textAnchor="middle" fontSize={11} fill="#94a3b8">
            {RING_NAME[ring.type] ?? ring.type}
          </text>
        </g>
      ))}
    </svg>
  );
}
const nodeTypes = { asset: memo(AssetNode), rings: memo(RingsNode) };

export function CoverageGraph({ id }: { id: string }) {
  const resource = useTaskGraph(id, true);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [fold, setFold] = useState<AssetGroup | null>(null);
  const [expanded, setExpanded] = useState<Record<string, number>>({});
  const [fullscreen, setFullscreen] = useState(false);
  const [nodes, setNodes, onNodesChange] = useNodesState<AnyCard>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<FlowEdge>([]);
  const [flow, setFlow] = useState<ReactFlowInstance<AnyCard, FlowEdge> | null>(null);

  // Connector nodes + presentation-only folding of large sibling sets, then the radial layout.
  const view = useMemo(() => {
    const assets = resource.data?.nodes ?? [];
    if (!assets.length) return null;
    const all = withConnectors(id, assets, resource.data?.edges ?? []);
    const visible = visibleCoverage(all.nodes, all.edges, expanded);
    const items: RadialItem[] = [
      ...visible.nodes.map((n) => ({ id: n.id, type: n.type ?? "asset", label: coverageLabel(n), record: n })),
      ...visible.groups.map((g) => ({ id: g.id, type: g.kind, label: `+${g.hidden.length}`, fold: g })),
    ];
    const links = [...visible.edges, ...visible.groups.map((g) => ({ src: g.parent, dst: g.id, rel: "contains" }))];
    return { items, visible, layout: radialLayout(items, links, all.root) };
  }, [resource.data, expanded, id]);

  const graph = useMemo(() => {
    if (!view) return null;
    const { items, layout } = view;
    const half = (layout.rings.at(-1)?.radius ?? 0) + 40;
    const assetNodes: AssetCard[] = items.map((item) => {
      const p = layout.positions.get(item.id)!;
      const size = item.fold ? 26 : (TYPE.get(item.type)?.size ?? 24);
      return {
        id: item.id,
        type: "asset",
        position: { x: p.x - size / 2, y: p.y - size / 2 },
        width: size,
        height: size,
        data: { item, depth: p.depth },
        ariaLabel: `${item.type} ${item.label}`,
      };
    });
    const ring: RingCard = {
      id: "__rings",
      type: "rings",
      position: { x: -half, y: -half },
      data: { rings: layout.rings, half },
      draggable: false,
      selectable: false,
      focusable: false,
      zIndex: -1,
      style: { pointerEvents: "none" },
    };
    const flowEdges: FlowEdge[] = [
      ...layout.tree.map((e) => ({
        id: `t:${e.src}>${e.dst}`,
        source: e.src,
        target: e.dst,
        type: "straight",
        style: { stroke: "#cbd5e1", strokeWidth: 1.2 },
      })),
      ...layout.cross.map((e) => ({
        id: `x:${e.src}>${e.dst}`,
        source: e.src,
        target: e.dst,
        type: "default",
        ariaLabel: `Also linked: ${e.src} to ${e.dst}`,
        style: { stroke: "#0d9488", strokeWidth: 1.2, strokeDasharray: "5 4", strokeOpacity: 0.7 },
      })),
    ];
    return { nodes: [ring, ...assetNodes] as AnyCard[], edges: flowEdges };
  }, [view]);

  const fit = useCallback(() => {
    if (flow) void flow.fitView({ padding: 0.08, maxZoom: 1.2, duration: 220 });
  }, [flow]);

  // Keep positions the user dragged to across refreshes; new nodes take their layout spot.
  useEffect(() => {
    if (!graph) return;
    setNodes((previous) => {
      const moved = new Map(previous.filter((n) => n.type === "asset").map((n) => [n.id, n.position]));
      return graph.nodes.map((n) => (n.type === "asset" && moved.has(n.id) ? { ...n, position: moved.get(n.id)! } : n));
    });
    setEdges(graph.edges);
  }, [graph, setNodes, setEdges]);

  useEffect(() => {
    if (!fullscreen) return;
    const escape = (e: KeyboardEvent) => e.key === "Escape" && !selected && !fold && setFullscreen(false);
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [fullscreen, selected, fold]);

  const arrange = () => {
    if (!graph) return;
    setNodes(graph.nodes);
    requestAnimationFrame(() => requestAnimationFrame(fit));
  };

  const coverage = resource.data?.coverage;
  const shown = view ? view.visible.nodes.filter((n) => !isConnector(n.id)).length : 0;

  return (
    <Card className={cn("flex min-h-0 flex-1 flex-col overflow-hidden", fullscreen && "fixed inset-2 z-30 shadow-2xl")}>
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
        <div className="mr-auto">
          <h2 className="text-sm font-semibold">Asset coverage</h2>
          <p className="text-xs text-muted-foreground">
            In scope {coverage?.in_scope ?? "—"} · Tested {coverage?.tested ?? "—"}
          </p>
        </div>
        <Button onClick={arrange} disabled={!graph} title="Return every node to its place on the rings">
          <Network className="h-3.5 w-3.5" /> Arrange
        </Button>
        <Button onClick={fit} disabled={!graph} title="Fit the whole tree in view">
          <Scan className="h-3.5 w-3.5" /> Fit view
        </Button>
        <Button size="icon" onClick={resource.reload} disabled={resource.loading} aria-label="Refresh coverage graph">
          <RefreshCw className={cn("h-3.5 w-3.5", resource.loading && "animate-spin")} />
        </Button>
        <Button size="icon" onClick={() => setFullscreen((v) => !v)} aria-label={fullscreen ? "Restore graph size" : "Expand graph"}>
          {fullscreen ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border px-4 py-1.5 text-[11px] text-muted-foreground" aria-label="Graph legend">
        {TYPES.map(({ key, name, Icon }) => (
          <span key={key} className="inline-flex items-center gap-1">
            <i className="inline-flex h-4 w-4 items-center justify-center rounded-full text-white" style={{ background: nodeColors[key] }}>
              <Icon className="h-2.5 w-2.5" />
            </i>
            {name}
          </span>
        ))}
        <span className="h-3 w-px bg-border" />
        <span className="inline-flex items-center gap-1"><i className="h-2.5 w-2.5 rounded-full bg-slate-500 ring-2 ring-emerald-500" />Tested</span>
        <span className="inline-flex items-center gap-1"><i className="h-2.5 w-2.5 rounded-full bg-slate-400" />Untested</span>
        <span className="inline-flex items-center gap-1"><i className="h-2.5 w-2.5 rounded-full border border-dashed border-slate-400 bg-white" />Context / out of scope</span>
        <span className="inline-flex items-center gap-1"><i className="w-4 border-t border-dashed border-teal-600" />Also linked (e.g. IP → service)</span>
        <span className="ml-auto">Rings = depth from the task scope · “+N” groups expand on click · Zoom in for outer labels</span>
      </div>
      <ErrorText message={resource.error} />
      {resource.data && !resource.data.complete && (
        <div className="flex items-center justify-between gap-2 border-b border-amber-200 bg-amber-50 px-4 py-1.5 text-xs text-amber-800">
          Partial graph · {resource.data.nodes.length}/{resource.data.total_nodes} assets loaded
          <Button size="xs" onClick={resource.loadMore} disabled={resource.loading}>
            Load more
          </Button>
        </div>
      )}
      <div className="relative min-h-[420px] flex-1 bg-slate-50" role="region" aria-label="Asset radial tree">
        {nodes.length > 0 ? (
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onInit={setFlow}
            nodeTypes={nodeTypes}
            fitView
            fitViewOptions={{ padding: 0.08, maxZoom: 1.2 }}
            minZoom={0.05}
            maxZoom={3}
            nodesConnectable={false}
            edgesReconnectable={false}
            deleteKeyCode={null}
            onlyRenderVisibleElements
            nodeDragThreshold={3}
            colorMode="light"
            onNodeClick={(_, node) => {
              if (node.type !== "asset") return;
              const item = (node as AssetCard).data.item;
              if (item.fold) setFold(item.fold);
              else if (!isConnector(item.id) && item.record) setSelected(item.record);
            }}
          >
            <Background gap={24} size={0.8} color="#e2e8f0" />
            <Controls showInteractive={false} />
            <MiniMap
              pannable
              zoomable
              nodeColor={(n) => (n.type === "asset" ? (nodeColors[(n as AssetCard).data.item.type] ?? "#94a3b8") : "transparent")}
              nodeStrokeColor={(n) => (n.type === "asset" ? "#ffffff" : "transparent")}
              maskColor="rgba(148,163,184,.12)"
            />
          </ReactFlow>
        ) : (
          <Empty title={!resource.data ? "Loading asset graph…" : resource.error ? "Graph unavailable" : "No linked assets yet"} />
        )}
        <span className="pointer-events-none absolute bottom-2 left-14 rounded bg-white/80 px-2 py-0.5 text-[11px] text-muted-foreground">
          {shown} assets shown
          {view?.visible.groups.length ? ` · ${view.visible.groups.length} collapsed groups` : ""} · Refreshes every 15s
        </span>
      </div>
      <Inspector id={id} node={selected} assets onClose={() => setSelected(null)} />
      <Dialog
        open={Boolean(fold)}
        onOpenChange={(v) => !v && setFold(null)}
        size="sheet"
        title={fold ? `${fold.hidden.length} more ${fold.kind.replaceAll("_", " ")} assets` : "Grouped assets"}
        description="These real assets are grouped to keep the tree readable."
      >
        <div className="space-y-1.5">
          {fold?.hidden.map((n) => (
            <button
              key={n.id}
              className="flex w-full items-center justify-between gap-2 rounded-md border border-border px-3 py-2 text-left text-sm hover:bg-muted/50"
              onClick={() => {
                setFold(null);
                setSelected(n);
              }}
            >
              <strong className="min-w-0 truncate font-medium">{n.label}</strong>
              <span className="shrink-0 text-xs text-muted-foreground">
                {n.tested ? "Tested" : n.in_scope ? "Untested" : "Context"} · #{n.id}
              </span>
            </button>
          ))}
          <Button
            className="mt-2"
            onClick={() => {
              if (fold) setExpanded((v) => ({ ...v, [fold.id]: (v[fold.id] ?? 20) + 20 }));
              setFold(null);
            }}
          >
            Show 20 more on the tree
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}
