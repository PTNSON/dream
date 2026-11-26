"use client";

import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, useEdgesState, useNodesState,
  type Edge as FlowEdge, type Node as FlowNode, type NodeProps, type ReactFlowInstance,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Bug, Compass, FlaskConical, Flag, Layers, Lightbulb, Maximize2, Minimize2, Network, RefreshCw, Scan, Target } from "lucide-react";
import { Button, Card, Checkbox, Empty, ErrorText } from "@/components/ui";
import { taskNodeTitle } from "@/lib/task-types";
import type { GraphNode } from "@/lib/task-graph";
import { explorationLayout, explorationView, foldExploration, type ExplorationViewEdge } from "@/lib/task-exploration";
import { cn } from "@/lib/utils";
import { kindLabel, nodeColors, useTaskGraph } from "./graph-shared";
import { Inspector } from "./inspector";

const ICONS = { begin: Flag, goal: Target, intent: Compass, fact: FlaskConical, finding: Bug, hint: Lightbulb, digest: Layers };
const EDGE_COLORS: Record<string, string> = {
  spawns: "#10b981", derived_from: "#8b5cf6", yields: "#f59e0b", proves: "#f43f5e", contains: "#cbd5e1", task_context: "#94a3b8",
};
const STATE_DOT: Record<string, string> = { running: "#2563eb", done: "#059669", met: "#059669", blocked: "#dc2626", open: "#8b5cf6" };

type RecordCard = FlowNode<{ record: GraphNode; folded: number }, "record">;

function RecordNode({ data }: NodeProps<RecordCard>) {
  const n = data.record;
  const color = nodeColors[n.kind] ?? "#64748b";
  const Icon = ICONS[n.kind as keyof typeof ICONS] ?? Flag;
  const live = n.kind === "intent" && n.state === "running";
  return (
    <div
      className={cn("w-[252px] rounded-lg border bg-white px-3 py-2.5 shadow-sm transition-shadow hover:shadow-md", live ? "border-blue-400 ring-2 ring-blue-100" : "border-slate-200")}
      style={{ borderTop: `3px solid ${color}` }}
    >
      <Handle type="target" position={Position.Left} className="!h-2 !w-2 !border-0 !bg-slate-300" />
      <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold" style={{ color }}>
        <Icon className="h-3.5 w-3.5" />
        {kindLabel(n.kind)}
        {Boolean(n.priority) && <span className="ml-auto rounded bg-slate-100 px-1 text-[10px] text-slate-500">P{n.priority}</span>}
      </div>
      <p className="line-clamp-3 text-[12px] leading-snug text-slate-800" title={taskNodeTitle(n)}>
        {n.kind === "begin" && taskNodeTitle(n) === "begin" ? "Task entry point" : taskNodeTitle(n)}
      </p>
      <div className="mt-2 flex items-center justify-between text-[10px] text-slate-500">
        <span className="inline-flex items-center gap-1">
          <i className="h-1.5 w-1.5 rounded-full" style={{ background: STATE_DOT[n.state] ?? "#94a3b8" }} />
          {n.state === "done" ? "Completed" : n.state === "met" ? "Achieved" : n.state}
          {data.folded ? ` · ${data.folded} records` : ""}
        </span>
        <span className="font-mono">#{n.id}</span>
      </div>
      <Handle type="source" position={Position.Right} className="!h-2 !w-2 !border-0 !bg-slate-300" />
    </div>
  );
}
const nodeTypes = { record: memo(RecordNode) };

export function ExplorationGraph({ id }: { id: string }) {
  const resource = useTaskGraph(id, false);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [nodes, setNodes, onNodesChange] = useNodesState<RecordCard>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<FlowEdge>([]);
  const [expanded, setExpanded] = useState(false);
  const [showContext, setShowContext] = useState(true);
  const [foldHistory, setFoldHistory] = useState(true);
  const [flow, setFlow] = useState<ReactFlowInstance<RecordCard, FlowEdge> | null>(null);
  const placementMode = useRef("");

  const complete = resource.data?.complete ?? false;
  const folded = useMemo(
    () => foldExploration(resource.data?.nodes ?? [], resource.data?.edges ?? [], complete, foldHistory),
    [resource.data, complete, foldHistory],
  );
  const view = useMemo(() => explorationView(folded.nodes, folded.edges, complete, showContext), [folded, complete, showContext]);
  // Re-layout only when the visible graph actually changes (polling returns equal data most of the time).
  const signature = resource.data ? JSON.stringify([view.nodes, view.edges, [...folded.members].map(([k, r]) => [k, r.length])]) : "";
  const graph = useMemo(() => {
    if (!signature) return null;
    const [records, links, counts] = JSON.parse(signature) as [GraphNode[], ExplorationViewEdge[], [string, number][]];
    const memberCounts = new Map(counts);
    const layout = explorationLayout(records, links);
    return {
      nodes: records.map(
        (record): RecordCard => ({
          id: record.id,
          type: "record",
          ariaLabel: `${record.kind} #${record.id}. Press Enter for details.`,
          width: 252,
          height: 140,
          position: layout.get(record.id)!,
          data: { record, folded: memberCounts.get(record.id) ?? 0 },
        }),
      ),
      edges: links.map(
        (edge): FlowEdge => ({
          id: JSON.stringify([edge.src, edge.dst, edge.rel]),
          source: edge.src,
          target: edge.dst,
          ariaLabel: `${edge.taskContext ? "Task context" : edge.rel}: ${edge.src} to ${edge.dst}`,
          style: {
            stroke: EDGE_COLORS[edge.rel] ?? "#a7b1bd",
            strokeWidth: edge.taskContext ? 1 : 1.7,
            strokeOpacity: edge.taskContext ? 0.4 : 0.8,
            strokeDasharray: edge.taskContext ? "5 5" : undefined,
          },
          markerEnd: edge.taskContext ? undefined : { type: MarkerType.ArrowClosed, color: EDGE_COLORS[edge.rel] ?? "#a7b1bd", width: 12, height: 12 },
        }),
      ),
    };
  }, [signature]);

  const fit = useCallback(() => {
    if (flow) void flow.fitView({ padding: 0.16, maxZoom: 1, duration: 220 });
  }, [flow]);

  useEffect(() => {
    if (!graph) return;
    const mode = `${id}:${foldHistory}:${showContext}`;
    const reset = placementMode.current !== mode;
    placementMode.current = mode;
    // Keep positions the user dragged to, unless the view mode changed.
    setNodes((previous) => {
      const positions = new Map(previous.map((n) => [n.id, n.position]));
      return graph.nodes.map((n) => ({ ...n, position: reset ? n.position : (positions.get(n.id) ?? n.position) }));
    });
    setEdges(graph.edges);
    if (reset && flow) {
      let next = 0;
      const frame = requestAnimationFrame(() => {
        next = requestAnimationFrame(fit);
      });
      return () => {
        cancelAnimationFrame(frame);
        cancelAnimationFrame(next);
      };
    }
  }, [graph, id, foldHistory, showContext, flow, fit, setNodes, setEdges]);

  useEffect(() => {
    if (!expanded) return;
    const escape = (e: KeyboardEvent) => e.key === "Escape" && !selected && setExpanded(false);
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [expanded, selected]);

  const arrange = () => {
    if (!graph) return;
    setNodes(graph.nodes);
    requestAnimationFrame(() => requestAnimationFrame(fit));
  };

  return (
    <Card className={cn("flex min-h-0 flex-1 flex-col overflow-hidden", expanded && "fixed inset-2 z-30 shadow-2xl")}>
      <div className="space-y-2 border-b border-border px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-auto">
            <h2 className="text-sm font-semibold">Exploration paths</h2>
            <p className="text-xs text-muted-foreground">
              {resource.data ? `${view.nodes.length} nodes · ${view.edges.length} connections` : "Loading graph…"}
              {folded.folded > 0 && ` · ${folded.folded} records grouped`}
            </p>
          </div>
          <Button onClick={arrange} disabled={!nodes.length} title="Arrange nodes from left to right">
            <Network className="h-3.5 w-3.5" /> Arrange
          </Button>
          <Button onClick={fit} disabled={!nodes.length} title="Fit the complete graph in view">
            <Scan className="h-3.5 w-3.5" /> Fit view
          </Button>
          <Button size="icon" onClick={resource.reload} disabled={resource.loading} aria-label="Refresh exploration graph">
            <RefreshCw className={cn("h-3.5 w-3.5", resource.loading && "animate-spin")} />
          </Button>
          <Button size="icon" onClick={() => setExpanded((v) => !v)} aria-label={expanded ? "Restore graph size" : "Expand graph"}>
            {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
          </Button>
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground" aria-label="Graph legend">
          {Object.entries(ICONS).map(([kind, Icon]) => (
            <span key={kind} className="inline-flex items-center gap-1">
              <i className="inline-flex h-4 w-4 items-center justify-center rounded text-white" style={{ background: nodeColors[kind] }}>
                <Icon className="h-2.5 w-2.5" />
              </i>
              {kindLabel(kind)}
            </span>
          ))}
          <span className="h-3 w-px bg-border" />
          {[["spawns", "Derived"], ["derived_from", "Intent chain"], ["yields", "Output"], ["proves", "Proof"]].map(([rel, label]) => (
            <span key={rel} className="inline-flex items-center gap-1">
              <i className="h-0.5 w-4 rounded" style={{ background: EDGE_COLORS[rel] }} />
              {label}
            </span>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-4 text-xs">
          <Checkbox checked={foldHistory} onChange={setFoldHistory} disabled={!complete} label="Group completed history" />
          <Checkbox checked={showContext} onChange={setShowContext} label={<span title="Dashed lines show task membership, not recorded reasoning or proof.">Task context</span>} />
          <span className="text-muted-foreground">Drag nodes · Scroll to zoom · Select for details</span>
        </div>
      </div>
      <ErrorText message={resource.error} />
      {resource.data && !complete && (
        <div className="flex items-center justify-between gap-2 border-b border-amber-200 bg-amber-50 px-4 py-1.5 text-xs text-amber-800">
          Partial graph · Load the remaining records to group history.
          <Button size="xs" onClick={resource.loadMore} disabled={resource.loading}>
            Load more graph data
          </Button>
        </div>
      )}
      <div className="relative min-h-[420px] flex-1 bg-slate-50" role="region" aria-label="Exploration graph">
        {nodes.length > 0 ? (
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onInit={setFlow}
            onKeyDownCapture={(event) => {
              if (event.key !== "Enter") return;
              const element = (event.target as HTMLElement).closest(".react-flow__node");
              const node = nodes.find((n) => n.id === element?.getAttribute("data-id"));
              if (node) {
                event.preventDefault();
                event.stopPropagation();
                setSelected(node.data.record);
              }
            }}
            nodeTypes={nodeTypes}
            fitView
            fitViewOptions={{ padding: 0.16, maxZoom: 1 }}
            minZoom={0.04}
            maxZoom={2}
            nodesConnectable={false}
            onlyRenderVisibleElements
            nodeDragThreshold={3}
            edgesReconnectable={false}
            deleteKeyCode={null}
            onNodeClick={(_, node) => setSelected(node.data.record)}
            colorMode="light"
          >
            <Background gap={22} size={0.8} color="#d6dbe3" />
            <Controls showInteractive={false} />
            <MiniMap nodeColor={(n) => nodeColors[String((n.data.record as GraphNode)?.kind)] ?? "#94a3b8"} pannable zoomable nodeBorderRadius={4} maskColor="rgba(148,163,184,.12)" />
          </ReactFlow>
        ) : (
          <Empty title={resource.error ? "Graph unavailable" : !resource.data ? "Loading graph…" : "No graph records yet"}>
            Nodes and connections appear as the engine records its work.
          </Empty>
        )}
      </div>
      <Inspector
        id={id}
        node={selected}
        assets={false}
        onClose={() => setSelected(null)}
        members={selected ? (folded.members.get(selected.id) ?? []) : []}
        onInspect={setSelected}
      />
    </Card>
  );
}
