"use client";

import { memo, useCallback, useEffect, useMemo, useState } from "react";
import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow, useEdgesState, useNodesState,
  type Edge as FlowEdge, type Node as FlowNode, type NodeProps, type ReactFlowInstance,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { BrainCircuit, Bug, Compass, FlaskConical, Flag, Layers, Lightbulb, Maximize2, Minimize2, RefreshCw, Scan, Target } from "lucide-react";
import { Button, Card, Checkbox, Empty, ErrorText } from "@/components/ui";
import { taskNodeTitle } from "@/lib/task-types";
import type { GraphNode } from "@/lib/task-graph";
import { explorationView, foldExploration, type ExplorationViewEdge } from "@/lib/task-exploration";
import { cn } from "@/lib/utils";
import { kindLabel, nodeColors, useTaskGraph } from "./graph-shared";
import { Inspector } from "./inspector";

const ICONS = {
  begin: Flag,
  goal: Target,
  intent: Compass,
  fact: FlaskConical,
  finding: Bug,
  hint: Lightbulb,
  digest: Layers,
};

const EDGE_COLORS: Record<string, string> = {
  spawns: "#10b981",
  derived_from: "#8b5cf6",
  yields: "#d97706",
  proves: "#e11d48",
  chains_to: "#dc2626", // Pivot: a later exploit branch builds on this finding
  contains: "#94a3b8",
  task_context: "#cbd5e1",
};

const STATE_DOT: Record<string, string> = {
  running: "#3b82f6",
  done: "#10b981",
  met: "#10b981",
  confirmed: "#e11d48",
  blocked: "#ef4444",
  stopped: "#64748b",
  open: "#8b5cf6",
};

const NODE_W = 240;
const NODE_H = 72;
const COL_GAP = 320;
const ROW_GAP = 88;

const COLUMNS = [
  { title: "1. Exploit branches", subtitle: "EntryPoints on exposures & Pivots (Planner)", kinds: ["intent"] },
  { title: "2. Evidence", subtitle: "Hypothesis → ExploitStep facts", kinds: ["fact"] },
  { title: "3. Impact", subtitle: "Confirmed vulnerabilities", kinds: ["finding"] },
  { title: "4. Goals", subtitle: "Objectives & milestones", kinds: ["goal"] },
];

const ENTRY_KINDS = new Set(["begin", "hint", "digest"]);

function roleColumnIndex(kind: string): number {
  const idx = COLUMNS.findIndex((c) => c.kinds.includes(kind));
  return idx >= 0 ? idx : 0;
}

function sharedColumnLayout(nodes: GraphNode[]) {
  const positions = new Map<string, { x: number; y: number }>();
  const buckets: GraphNode[][] = [[], [], [], []];

  for (const n of nodes) {
    if (ENTRY_KINDS.has(n.kind)) continue;
    buckets[roleColumnIndex(n.kind)].push(n);
  }

  buckets.forEach((bucket, colIdx) => {
    bucket.sort((a, b) => Number(a.id) - Number(b.id));
    bucket.forEach((n, rowIdx) => {
      positions.set(n.id, {
        x: 32 + colIdx * COL_GAP,
        y: 72 + rowIdx * ROW_GAP,
      });
    });
  });

  return { positions, counts: buckets.map((b) => b.length) };
}

type SharedCardData = {
  record: GraphNode;
  folded: number;
  dimmed: boolean;
  highlighted: boolean;
};
type SharedCard = FlowNode<SharedCardData, "shared">;

function SharedRoleNode({ data, selected }: NodeProps<SharedCard>) {
  const { record: n, folded, dimmed, highlighted } = data;
  const color = nodeColors[n.kind] ?? "#64748b";
  const Icon = ICONS[n.kind as keyof typeof ICONS] ?? Flag;
  const isFinding = n.kind === "finding";
  const live = n.kind === "intent" && n.state === "running";
  const title = n.kind === "begin" && taskNodeTitle(n) === "begin" ? "Task entry point" : taskNodeTitle(n);

  return (
    <div
      className={cn(
        "flex h-[72px] w-[240px] items-center gap-2.5 rounded-xl border px-3 py-2 text-left shadow-xs transition-all duration-150",
        isFinding
          ? "border-rose-300 bg-rose-50/95 text-rose-950"
          : "border-slate-200 bg-white text-slate-800",
        live && "border-blue-400 ring-2 ring-blue-100",
        highlighted && !selected && "border-violet-400 shadow-md ring-2 ring-violet-200/70",
        selected && "border-brand shadow-md ring-2 ring-brand/30",
        dimmed && "opacity-30",
      )}
    >
      <Handle type="target" position={Position.Left} className="!h-2 !w-2 !border-0 !bg-slate-300" />
      <div
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-white"
        style={{ background: color }}
      >
        <Icon className="h-4 w-4" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5 text-[10px]">
          <span className="font-semibold uppercase tracking-wider" style={{ color }}>
            {kindLabel(n.kind)}
          </span>
          <span className="font-mono text-slate-400">#{n.id}</span>
          {Boolean(n.priority) && (
            <span className="rounded bg-slate-100 px-1 text-[9px] text-slate-600">P{n.priority}</span>
          )}
          <i
            className="ml-auto h-2 w-2 shrink-0 rounded-full"
            title={n.state}
            style={{ background: STATE_DOT[n.state] ?? "#94a3b8" }}
          />
        </div>
        <p className="mt-0.5 line-clamp-2 text-[11px] leading-tight text-slate-700" title={title}>
          {title}
        </p>
        {folded > 0 && <span className="text-[9px] text-slate-400">+{folded} grouped</span>}
      </div>
      <Handle type="source" position={Position.Right} className="!h-2 !w-2 !border-0 !bg-slate-300" />
    </div>
  );
}

type HeaderCard = FlowNode<{ title: string; subtitle: string; count: number }, "colheader">;

function ColumnHeaderNode({ data }: NodeProps<HeaderCard>) {
  return (
    <div className="pointer-events-none flex w-[240px] items-center justify-between rounded-lg border border-slate-200/80 bg-slate-100/90 px-3 py-1.5 backdrop-blur-xs">
      <div>
        <div className="text-[11px] font-bold text-slate-800">{data.title}</div>
        <div className="text-[10px] text-slate-500">{data.subtitle}</div>
      </div>
      <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-600 shadow-2xs">
        {data.count}
      </span>
    </div>
  );
}

const nodeTypes = { shared: memo(SharedRoleNode), colheader: memo(ColumnHeaderNode) };
type AnyFlowNode = SharedCard | HeaderCard;

export function ExplorationGraph({ id }: { id: string }) {
  const resource = useTaskGraph(id);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [nodes, setNodes, onNodesChange] = useNodesState<AnyFlowNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<FlowEdge>([]);
  const [expanded, setExpanded] = useState(false);
  const [showContext, setShowContext] = useState(false);
  const [foldHistory, setFoldHistory] = useState(true);
  const [flow, setFlow] = useState<ReactFlowInstance<AnyFlowNode, FlowEdge> | null>(null);

  const complete = resource.data?.complete ?? false;
  const folded = useMemo(
    () => foldExploration(resource.data?.nodes ?? [], resource.data?.edges ?? [], complete, foldHistory),
    [resource.data, complete, foldHistory],
  );
  const view = useMemo(
    () => explorationView(folded.nodes, folded.edges, complete, showContext),
    [folded, complete, showContext],
  );

  const nodeById = useMemo(() => new Map(view.nodes.map((n) => [n.id, n])), [view.nodes]);
  const focusId = hoveredId ?? selected?.id ?? null;

  // Compute direct neighbors & incoming/outgoing summary for the Planner Lens bar
  const focusSummary = useMemo(() => {
    if (!focusId) return null;
    const focusNode = nodeById.get(focusId);
    if (!focusNode) return null;
    const incoming: string[] = [];
    const outgoing: string[] = [];
    const connectedIds = new Set<string>([focusId]);
    for (const e of view.edges) {
      if (e.dst === focusId) {
        incoming.push(e.src);
        connectedIds.add(e.src);
      }
      if (e.src === focusId) {
        outgoing.push(e.dst);
        connectedIds.add(e.dst);
      }
    }
    return { focusNode, incoming, outgoing, connectedIds };
  }, [focusId, nodeById, view.edges]);

  const entryNodes = useMemo(() => view.nodes.filter((n) => ENTRY_KINDS.has(n.kind)), [view.nodes]);
  const columnNodes = useMemo(() => view.nodes.filter((n) => !ENTRY_KINDS.has(n.kind)), [view.nodes]);

  const baseGraph = useMemo(() => {
    if (!columnNodes.length) return null;
    const { positions, counts } = sharedColumnLayout(columnNodes);

    const headerNodes: HeaderCard[] = COLUMNS.map((col, idx) => ({
      id: `__col_${idx}`,
      type: "colheader",
      position: { x: 32 + idx * COL_GAP, y: 12 },
      width: NODE_W,
      height: 44,
      draggable: false,
      selectable: false,
      focusable: false,
      data: { title: col.title, subtitle: col.subtitle, count: counts[idx] },
    }));

    const recordNodes: SharedCard[] = columnNodes.map((record) => ({
      id: record.id,
      type: "shared",
      width: NODE_W,
      height: NODE_H,
      position: positions.get(record.id) ?? { x: 0, y: 0 },
      data: {
        record,
        folded: folded.members.get(record.id)?.length ?? 0,
        dimmed: false,
        highlighted: false,
      },
    }));

    const colIds = new Set(columnNodes.map((n) => n.id));
    const flowEdges: FlowEdge[] = view.edges
      .filter((edge) => colIds.has(edge.src) && colIds.has(edge.dst))
      .map((edge) => ({
        id: JSON.stringify([edge.src, edge.dst, edge.rel]),
        source: edge.src,
        target: edge.dst,
        type: "default",
        style: {
          stroke: EDGE_COLORS[edge.rel] ?? "#94a3b8",
          strokeWidth: 1.2,
          strokeOpacity: 0.16,
          strokeDasharray: edge.taskContext ? "4 4" : undefined,
        },
        markerEnd: edge.taskContext
          ? undefined
          : { type: MarkerType.ArrowClosed, color: EDGE_COLORS[edge.rel] ?? "#94a3b8", width: 10, height: 10 },
      }));

    return { nodes: [...headerNodes, ...recordNodes] as AnyFlowNode[], edges: flowEdges };
  }, [columnNodes, view.edges, folded.members]);

  useEffect(() => {
    if (!baseGraph) return;
    setNodes(baseGraph.nodes);
    setEdges(baseGraph.edges);
  }, [baseGraph, setNodes, setEdges]);

  // Apply Planner Decision Lens dimming/highlighting dynamically
  const renderedNodes = useMemo(() => {
    if (!focusSummary) return nodes;
    return nodes.map((n) => {
      if (n.type !== "shared") return n;
      const isConnected = focusSummary.connectedIds.has(n.id);
      return {
        ...n,
        data: {
          ...n.data,
          dimmed: !isConnected,
          highlighted: isConnected && n.id !== focusId,
        },
      };
    });
  }, [nodes, focusSummary, focusId]);

  const renderedEdges = useMemo(() => {
    if (!focusSummary) return edges;
    return edges.map((e) => {
      const isIn = e.target === focusId;
      const isOut = e.source === focusId;
      const active = isIn || isOut;
      return {
        ...e,
        animated: active,
        zIndex: active ? 10 : 0,
        style: {
          ...e.style,
          stroke: isIn ? "#8b5cf6" : isOut ? "#e11d48" : (e.style?.stroke ?? "#94a3b8"),
          strokeWidth: active ? 2.4 : 1,
          strokeOpacity: active ? 0.95 : 0.05,
        },
      };
    });
  }, [edges, focusSummary, focusId]);

  const fit = useCallback(() => {
    if (flow) void flow.fitView({ padding: 0.1, maxZoom: 1, duration: 220 });
  }, [flow]);

  useEffect(() => {
    if (!expanded) return;
    const escape = (e: KeyboardEvent) => e.key === "Escape" && !selected && setExpanded(false);
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [expanded, selected]);

  return (
    <Card className={cn("flex min-h-0 w-full min-w-0 flex-1 flex-col overflow-hidden", expanded && "fixed inset-2 z-30 shadow-2xl")}>
      <div className="space-y-2 border-b border-border px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-auto">
            <h2 className="text-sm font-semibold">Shared Exploitation Graph · Planner Decision Hub</h2>
            <p className="text-xs text-muted-foreground">
              {resource.data ? `${view.nodes.length} shared nodes · ${view.edges.length} links` : "Loading shared graph…"}
              {folded.folded > 0 && ` · ${folded.folded} grouped`}
            </p>
          </div>
          <Checkbox checked={foldHistory} onChange={setFoldHistory} disabled={!complete} label="Group completed" />
          <Checkbox checked={showContext} onChange={setShowContext} label="Task context" />
          <Button size="xs" onClick={fit} disabled={!nodes.length}>
            <Scan className="h-3.5 w-3.5" /> Fit view
          </Button>
          <Button size="icon" onClick={resource.reload} disabled={resource.loading} aria-label="Refresh graph">
            <RefreshCw className={cn("h-3.5 w-3.5", resource.loading && "animate-spin")} />
          </Button>
          <Button size="icon" onClick={() => setExpanded((v) => !v)} aria-label={expanded ? "Restore size" : "Expand view"}>
            {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
          </Button>
        </div>

        {/* Live Planner Decision Lens + Separate Start Entry */}
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs">
          {entryNodes.map((entry) => {
            const Icon = ICONS[entry.kind as keyof typeof ICONS] ?? Flag;
            return (
              <button
                key={entry.id}
                type="button"
                onMouseEnter={() => setHoveredId(entry.id)}
                onMouseLeave={() => setHoveredId(null)}
                onClick={() => setSelected(entry)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-md border bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 shadow-2xs transition-colors hover:border-slate-300",
                  focusId === entry.id ? "border-brand ring-1 ring-brand/30" : "border-slate-200",
                )}
              >
                <Icon className="h-3 w-3 text-slate-500" />
                <span>{entry.kind === "begin" ? "Start Entry" : kindLabel(entry.kind)} #{entry.id}</span>
              </button>
            );
          })}
          {entryNodes.length > 0 && <span className="h-3.5 w-px bg-slate-200" />}
          <BrainCircuit className="h-4 w-4 shrink-0 text-violet-600" />
          {focusSummary ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-slate-800">
                {kindLabel(focusSummary.focusNode.kind)} #{focusSummary.focusNode.id}:
              </span>
              <span className="inline-flex items-center gap-1 rounded bg-violet-100 px-1.5 py-0.5 text-[11px] font-medium text-violet-800">
                Planner read {focusSummary.incoming.length} input{focusSummary.incoming.length === 1 ? "" : "s"}
              </span>
              <span className="text-slate-400">→</span>
              <span className="inline-flex items-center gap-1 rounded bg-rose-100 px-1.5 py-0.5 text-[11px] font-medium text-rose-800">
                Spawned / yielded {focusSummary.outgoing.length} output{focusSummary.outgoing.length === 1 ? "" : "s"}
              </span>
              <span className="text-muted-foreground">· Click node to inspect full evidence</span>
            </div>
          ) : (
            <span className="text-slate-600">
              Workers record <strong>Shared Facts</strong> & <strong>Findings</strong> into this shared graph; <strong>Planner</strong> reads them to spawn new <strong>Intents</strong>. Hover any node to trace Planner decisions.
            </span>
          )}
        </div>
      </div>

      <ErrorText message={resource.error} />
      {resource.data && !complete && (
        <div className="flex items-center justify-between gap-2 border-b border-amber-200 bg-amber-50 px-4 py-1.5 text-xs text-amber-800">
          Partial graph · Load remaining records to group history.
          <Button size="xs" onClick={resource.loadMore} disabled={resource.loading}>
            Load more
          </Button>
        </div>
      )}

      <div className="relative min-h-[460px] flex-1 bg-white" role="region" aria-label="Shared exploitation graph">
        {nodes.length > 0 ? (
          <ReactFlow
            nodes={renderedNodes}
            edges={renderedEdges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onInit={setFlow}
            nodeTypes={nodeTypes}
            fitView
            fitViewOptions={{ padding: 0.1, maxZoom: 1 }}
            minZoom={0.1}
            maxZoom={2}
            nodesConnectable={false}
            edgesReconnectable={false}
            deleteKeyCode={null}
            onNodeMouseEnter={(_, node) => node.type === "shared" && setHoveredId(node.id)}
            onNodeMouseLeave={() => setHoveredId(null)}
            onNodeClick={(_, node) => node.type === "shared" && setSelected(node.data.record)}
            onPaneClick={() => setSelected(null)}
            colorMode="light"
          >
            <Background gap={22} size={0.8} color="#e2e8f0" />
            <Controls showInteractive={false} />
          </ReactFlow>
        ) : (
          <Empty title={resource.error ? "Graph unavailable" : !resource.data ? "Loading shared graph…" : "No graph records yet"} />
        )}
      </div>

      <Inspector
        id={id}
        node={selected}
        onClose={() => setSelected(null)}
        members={selected ? (folded.members.get(selected.id) ?? []) : []}
        onInspect={setSelected}
      />
    </Card>
  );
}
