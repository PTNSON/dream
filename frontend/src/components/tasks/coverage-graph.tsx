"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts";
import { Disc, GitFork, Maximize2, Minimize2, RefreshCw } from "lucide-react";
import { Button, Card, Empty, ErrorText } from "@/components/ui";
import { coverageLabel } from "@/lib/task-coverage";
import type { GraphEdge, GraphNode } from "@/lib/task-graph";
import { cn } from "@/lib/utils";
import { useTaskGraph } from "./graph-shared";
import { Inspector } from "./inspector";

type ViewMode = "sunburst" | "tree";

type ETreeNode = {
  name: string;
  value?: number;
  nodeId?: string;
  rawNode?: GraphNode;
  itemStyle?: { color: string; borderColor?: string; borderWidth?: number };
  label?: { color?: string; fontWeight?: number };
  children?: ETreeNode[];
};

function statusColor(n: GraphNode) {
  if (n.tested) return "#10b981"; // emerald-500
  if (n.in_scope) return "#94a3b8"; // slate-400
  return "#f59e0b"; // amber-500 (context / out of scope)
}

function buildHierarchy(id: string, nodes: GraphNode[], edges: GraphEdge[]): ETreeNode {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const childrenMap = new Map<string, GraphNode[]>();
  const hasParent = new Set<string>();

  for (const e of edges) {
    const src = byId.get(e.src);
    const dst = byId.get(e.dst);
    if (!src || !dst || src.id === dst.id) continue;
    const list = childrenMap.get(src.id) ?? [];
    if (!list.some((x) => x.id === dst.id)) {
      list.push(dst);
      childrenMap.set(src.id, list);
      hasParent.add(dst.id);
    }
  }

  const visited = new Set<string>();

  function toNode(n: GraphNode): ETreeNode | null {
    if (visited.has(n.id)) return null;
    visited.add(n.id);
    const kids = (childrenMap.get(n.id) ?? []).sort(
      (a, b) => Number(!!b.tested) - Number(!!a.tested) || coverageLabel(a).localeCompare(coverageLabel(b)),
    );
    const childNodes: ETreeNode[] = [];
    for (const k of kids) {
      const c = toNode(k);
      if (c) childNodes.push(c);
    }
    const color = statusColor(n);
    return {
      name: coverageLabel(n),
      nodeId: n.id,
      rawNode: n,
      value: childNodes.length ? undefined : 1,
      itemStyle: { color, borderColor: "#ffffff", borderWidth: 1.5 },
      children: childNodes.length ? childNodes : undefined,
    };
  }

  const roots = nodes.filter((n) => !hasParent.has(n.id));
  const rootChildren: ETreeNode[] = [];
  for (const r of roots) {
    const item = toNode(r);
    if (item) rootChildren.push(item);
  }
  for (const n of nodes) {
    if (!visited.has(n.id)) {
      const item = toNode(n);
      if (item) rootChildren.push(item);
    }
  }

  return {
    name: `Task #${id} Scope`,
    itemStyle: { color: "#334155", borderColor: "#ffffff", borderWidth: 2 },
    children: rootChildren,
  };
}

export function CoverageGraph({ id }: { id: string }) {
  const resource = useTaskGraph(id, true);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [mode, setMode] = useState<ViewMode>("sunburst");

  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  const hierarchy = useMemo(() => {
    const nodes = resource.data?.nodes ?? [];
    if (!nodes.length) return null;
    return buildHierarchy(id, nodes, resource.data?.edges ?? []);
  }, [id, resource.data]);

  const nodeById = useMemo(
    () => new Map((resource.data?.nodes ?? []).map((n) => [n.id, n])),
    [resource.data],
  );

  useEffect(() => {
    if (!fullscreen) return;
    const escape = (e: KeyboardEvent) => e.key === "Escape" && !selected && setFullscreen(false);
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [fullscreen, selected]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !hierarchy) return;

    const chart = chartRef.current ?? echarts.init(el);
    chartRef.current = chart;

    const tooltip = {
      trigger: "item" as const,
      confine: true,
      backgroundColor: "#0f172a",
      borderColor: "#334155",
      textStyle: { color: "#f8fafc", fontSize: 12 },
      formatter: (params: unknown) => {
        const p = params as { data?: ETreeNode };
        const n = p.data?.rawNode;
        if (!n) return p.data?.name ?? "";
        const status = n.tested ? "Tested" : n.in_scope ? "Untested (in scope)" : "Out of scope / Context";
        return `<div>
          <div style="font-weight:600">${coverageLabel(n)}</div>
          <div style="font-size:11px;opacity:0.85;margin-top:2px">${n.type ?? "asset"} · #${n.id} · ${status}</div>
          <div style="font-size:10px;opacity:0.65;margin-top:4px">Click to inspect</div>
        </div>`;
      },
    };

    if (mode === "sunburst") {
      chart.setOption(
        {
          tooltip,
          series: [
            {
              type: "sunburst",
              data: hierarchy.children ?? [],
              radius: ["14%", "72%"],
              sort: undefined,
              emphasis: { focus: "ancestor" },
              label: {
                rotate: "radial",
                minAngle: 8,
                fontSize: 11,
                color: "#0f172a",
                width: 96,
                overflow: "truncate",
              },
              itemStyle: {
                borderRadius: 4,
                borderWidth: 1.5,
                borderColor: "#ffffff",
              },
              levels: [
                {},
                { r0: "14%", r: "30%", label: { rotate: "tangential", fontWeight: "bold", color: "#ffffff", width: 80 } },
                { r0: "30%", r: "48%", label: { rotate: "tangential", color: "#ffffff", width: 80 } },
                { r0: "48%", r: "72%", label: { align: "left", color: "#1e293b", width: 96, overflow: "truncate" } },
              ],
            },
          ],
        },
        true,
      );
    } else {
      chart.setOption(
        {
          tooltip,
          series: [
            {
              type: "tree",
              data: [hierarchy],
              layout: "orthogonal",
              orient: "LR",
              roam: true,
              top: "6%",
              left: "10%",
              bottom: "6%",
              right: "22%",
              symbolSize: 11,
              initialTreeDepth: 4,
              expandAndCollapse: false,
              edgeShape: "curve",
              lineStyle: { color: "#cbd5e1", width: 1.5 },
              label: {
                position: "left",
                verticalAlign: "middle",
                align: "right",
                fontSize: 11,
                color: "#334155",
              },
              leaves: {
                label: {
                  position: "right",
                  verticalAlign: "middle",
                  align: "left",
                  fontSize: 11,
                },
              },
              emphasis: { focus: "descendant" },
            },
          ],
        },
        true,
      );
    }

    chart.off("click");
    chart.on("click", (params: unknown) => {
      const p = params as { data?: ETreeNode };
      const nodeId = p.data?.nodeId;
      if (nodeId) {
        const found = nodeById.get(nodeId);
        if (found) setSelected(found);
      }
    });

    const onResize = () => chart.resize();
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
    };
  }, [hierarchy, mode, nodeById]);

  useEffect(() => {
    chartRef.current?.resize();
  }, [fullscreen]);

  useEffect(() => {
    return () => {
      chartRef.current?.dispose();
      chartRef.current = null;
    };
  }, []);

  const coverage = resource.data?.coverage;
  const pct =
    coverage && coverage.in_scope > 0
      ? Math.round((coverage.tested / coverage.in_scope) * 100)
      : 0;

  return (
    <Card className={cn("flex min-h-0 flex-1 flex-col overflow-hidden", fullscreen && "fixed inset-2 z-30 shadow-2xl")}>
      <div className="space-y-2 border-b border-border px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-auto">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold">Asset coverage (ECharts)</h2>
              {coverage && (
                <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
                  {pct}% covered
                </span>
              )}
            </div>
            <p className="text-xs text-muted-foreground">
              In scope {coverage?.in_scope ?? "—"} · Tested {coverage?.tested ?? "—"} · Refreshes every 15s
            </p>
          </div>

          <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setMode("sunburst")}
              className={cn(
                "inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium transition-colors",
                mode === "sunburst" ? "bg-background text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground",
              )}
            >
              <Disc className="h-3.5 w-3.5" /> Sunburst
            </button>
            <button
              type="button"
              onClick={() => setMode("tree")}
              className={cn(
                "inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium transition-colors",
                mode === "tree" ? "bg-background text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground",
              )}
            >
              <GitFork className="h-3.5 w-3.5" /> Tree Graph
            </button>
          </div>

          <Button size="icon" onClick={resource.reload} disabled={resource.loading} aria-label="Refresh coverage graph">
            <RefreshCw className={cn("h-3.5 w-3.5", resource.loading && "animate-spin")} />
          </Button>
          <Button size="icon" onClick={() => setFullscreen((v) => !v)} aria-label={fullscreen ? "Restore size" : "Expand graph"}>
            {fullscreen ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-[11px] text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <i className="h-2.5 w-2.5 rounded-full bg-emerald-500" /> Tested
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i className="h-2.5 w-2.5 rounded-full bg-slate-400" /> Untested (in scope)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i className="h-2.5 w-2.5 rounded-full bg-amber-500" /> Context / out of scope
          </span>
          <span className="ml-auto">
            {mode === "sunburst"
              ? "Hover to highlight path · Click sector to inspect or zoom"
              : "Scroll to zoom · Drag to pan · Click node to inspect"}
          </span>
        </div>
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

      <div className="relative min-h-[460px] flex-1 bg-white" role="region" aria-label="ECharts asset coverage graph">
        {hierarchy ? (
          <div ref={containerRef} className="h-full w-full min-h-[460px]" />
        ) : (
          <Empty title={!resource.data ? "Loading asset graph…" : resource.error ? "Graph unavailable" : "No linked assets yet"} />
        )}
      </div>

      <Inspector id={id} node={selected} assets onClose={() => setSelected(null)} />
    </Card>
  );
}
