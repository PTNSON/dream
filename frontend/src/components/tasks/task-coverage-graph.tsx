"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Graph, NodeData, GraphData } from "@antv/g6";
import { GlobeIcon } from "@phosphor-icons/react/dist/csr/Globe";
import { GraphIcon } from "@phosphor-icons/react/dist/csr/Graph";
import { HardDrivesIcon } from "@phosphor-icons/react/dist/csr/HardDrives";
import { RadioIcon } from "@phosphor-icons/react/dist/csr/Radio";
import { LinkIcon } from "@phosphor-icons/react/dist/csr/Link";
import { DotsThreeIcon } from "@phosphor-icons/react/dist/csr/DotsThree";
import { PlusIcon } from "@phosphor-icons/react/dist/csr/Plus";
import { MinusIcon } from "@phosphor-icons/react/dist/csr/Minus";
import { CornersOutIcon } from "@phosphor-icons/react/dist/csr/CornersOut";
import { ArrowClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowClockwise";
import { ArrowsOutIcon } from "@phosphor-icons/react/dist/csr/ArrowsOut";
import {
  coverageLabel,
  visibleCoverage,
  type AssetGroup,
} from "@/lib/task-coverage";
import type { GraphNode } from "@/lib/task-graph";
import { TaskButton, TaskDialog, TaskEmpty, TaskError } from "./task-ui";
import { GraphInspector, nodeColors, useTaskGraph } from "./task-graphs";
import styles from "./workspace.module.css";

const assetTypes = [
  { key: "scope_root", name: "Task root", Icon: GlobeIcon, size: 44 },
  { key: "company", name: "Company", Icon: GraphIcon, size: 40 },
  { key: "root_domain", name: "Root domain", Icon: GlobeIcon, size: 38 },
  { key: "subdomain", name: "Subdomain", Icon: GraphIcon, size: 30 },
  { key: "ip", name: "IP", Icon: HardDrivesIcon, size: 28 },
  { key: "service", name: "Service", Icon: RadioIcon, size: 26 },
  { key: "endpoint", name: "Endpoint", Icon: LinkIcon, size: 20 },
];
type Datum = {
  kind: string;
  tested: boolean;
  scope: boolean;
  context: boolean;
  fold: boolean;
  label: string;
  size: number;
};
const datum = (node: NodeData) => node.data as Datum;

export function TaskCoverageGraph({ id }: { id: string }) {
  const resource = useTaskGraph(id, true),
    [selected, setSelected] = useState<GraphNode | null>(null),
    [fold, setFold] = useState<AssetGroup | null>(null),
    [expanded, setExpanded] = useState<Record<string, number>>({}),
    [fullscreen, setFullscreen] = useState(false),
    [engineError, setEngineError] = useState<string | null>(null);
  const container = useRef<HTMLDivElement>(null),
    legend = useRef<HTMLDivElement>(null),
    graphRef = useRef<Graph | null>(null),
    applyRef = useRef<() => void>(() => {});
  const visible = useMemo(
    () => {
      const assets = resource.data?.nodes ?? [];
      if (!assets.length) return visibleCoverage([], [], expanded);
      const edges = resource.data?.edges ?? [];
      const byId = new Map(assets.map((asset) => [asset.id, asset]));
      const incoming = new Set(edges.map((edge) => edge.dst));
      const companyIds = [...new Set(assets.map((asset) => asset.company_id)
        .filter((value): value is string | number => value !== null && value !== undefined))];
      const companyNames = new Map(assets.filter((asset) => asset.company_id && asset.company_name)
        .map((asset) => [String(asset.company_id), asset.company_name!]));
      const root = `scope-root:${id}`;
      const connectors: GraphNode[] = [{ id: root, kind: "asset", state: "context",
        type: "scope_root", label: "Task scope", in_scope: false, context_only: true }];
      const connectorEdges = [] as { src: string; dst: string; rel: string }[];
      for (const companyId of companyIds) {
        const company = `company:${companyId}`;
        connectors.push({ id: company, kind: "asset", state: "context", type: "company",
          label: companyNames.get(String(companyId)) ?? `Company #${companyId}`, in_scope: false, context_only: true });
        connectorEdges.push({ src: root, dst: company, rel: "contains" });
      }
      for (const asset of assets) {
        const parentInCompany = edges.some((edge) => edge.dst === asset.id &&
          byId.get(edge.src)?.company_id === asset.company_id);
        if (asset.company_id && !parentInCompany) {
          connectorEdges.push({ src: `company:${asset.company_id}`, dst: asset.id, rel: "owns" });
        } else if (!asset.company_id && !incoming.has(asset.id)) {
          connectorEdges.push({ src: root, dst: asset.id, rel: "contains" });
        }
      }
      return visibleCoverage([...connectors, ...assets], [...connectorEdges, ...edges], expanded);
    },
    [resource.data, expanded, id],
  );
  const current = useRef(visible);
  current.current = visible;
  const layoutTypes = useRef<Map<string, string>>(new Map());
  layoutTypes.current = new Map([
    ...visible.nodes.map((n) => [n.id, n.type ?? "asset"] as [string, string]),
    ...visible.groups.map((g) => [g.id, g.kind] as [string, string]),
  ]);
  const signature = JSON.stringify([
    visible.nodes.map((n) => [
      n.id,
      n.type,
      n.label,
      n.tested,
      n.in_scope,
      n.context_only,
    ]),
    visible.edges,
    visible.groups.map((g) => [g.id, g.hidden.map((n) => n.id)]),
  ]);
  useEffect(() => {
    let disposed = false,
      graph: Graph | null = null,
      rendering = false,
      queued = false,
      lastSignature = "";
    const icons: Record<string, string> = {};
    legend.current
      ?.querySelectorAll<SVGElement>("[data-asset-icon] svg")
      .forEach((svg) => {
        const clone = svg.cloneNode(true) as SVGElement;
        clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
        const iconColor =
          svg.parentElement!.dataset.assetIcon === "fold"
            ? "#64748b"
            : "#ffffff";
        clone.setAttribute("fill", iconColor);
        clone.setAttribute("color", iconColor);
        icons[svg.parentElement!.dataset.assetIcon!] =
          `data:image/svg+xml,${encodeURIComponent(clone.outerHTML)}`;
      });
    const data = (): GraphData => {
      const view = current.current;
      const nodes: NodeData[] = view.nodes.map((n) => ({
        id: n.id,
        data: {
          kind: n.type ?? "asset",
          tested: !!n.tested,
          scope: !!n.in_scope,
          context: !!n.context_only,
          fold: false,
          label: coverageLabel(n),
          size: assetTypes.find((t) => t.key === n.type)?.size ?? 26,
        },
      }));
      for (const group of view.groups)
        nodes.push({
          id: group.id,
          data: {
            kind: group.kind,
            tested: false,
            scope: false,
            context: false,
            fold: true,
            label: `+${group.hidden.length} ${group.kind.replaceAll("_", " ")}`,
            size: 24,
          },
        });
      return {
        nodes,
        edges: [
          ...view.edges.map((e) => ({
            id: JSON.stringify([e.src, e.dst, e.rel]),
            source: e.src,
            target: e.dst,
          })),
          ...view.groups.map((g) => ({
            id: g.id + ":edge",
            source: g.parent,
            target: g.id,
          })),
        ],
      };
    };
    const apply = async () => {
      if (!graph || disposed || graph.destroyed) return;
      if (rendering) {
        queued = true;
        return;
      }
      const next = data(),
        sig = JSON.stringify(next);
      if (sig === lastSignature || !next.nodes?.length) return;
      rendering = true;
      queued = false;
      try {
        graph.setData(next);
        await graph.render();
        if (!disposed && graph.getZoom() > 1.5) await graph.zoomTo(1.5, false);
        if (!disposed) {
          lastSignature = sig;
          setEngineError(null);
        }
      } catch (e) {
        if (!disposed && !graph.destroyed)
          setEngineError(
            e instanceof Error ? e.message : "Could not render asset graph.",
          );
      } finally {
        rendering = false;
        if (queued && !disposed) void apply();
      }
    };
    applyRef.current = () => void apply();
    void import("@antv/g6")
      .then(({ Graph }) => {
        if (disposed || !container.current) return;
        graph = new Graph({
          container: container.current,
          autoResize: true,
          autoFit: { type: "view", animation: false },
          padding: [70, 70, 70, 70],
          animation: true,
          background: "#f0f2f7",
          zoomRange: [0.1, 4],
          node: {
            type: "circle",
            style: {
              size: (n) => datum(n).size,
              fill: (n) =>
                datum(n).fold
                  ? "#eef1f5"
                  : datum(n).tested
                    ? (nodeColors[datum(n).kind] ?? "#738294")
                    : datum(n).scope
                      ? "#94a1af"
                      : "#c8d1dc",
              stroke: (n) => (datum(n).tested ? "#16815c" : "#91a0b0"),
              lineWidth: (n) => (datum(n).tested ? 1.6 : 1),
              lineDash: (n) =>
                datum(n).fold || !datum(n).scope ? [3, 3] : [0],
              iconSrc: (n) => icons[datum(n).fold ? "fold" : datum(n).kind],
              iconWidth: (n) => Math.max(11, datum(n).size * 0.55),
              iconHeight: (n) => Math.max(11, datum(n).size * 0.55),
              labelText: (n) => {
                const label = datum(n).label;
                return label.length > 30 ? label.slice(0, 29) + "…" : label;
              },
              labelFontSize: 10,
              labelFontFamily: "Segoe UI, sans-serif",
              labelPlacement: "bottom",
              labelFill: "#526176",
              labelBackground: true,
              labelBackgroundFill: "#ffffff",
              labelBackgroundRadius: 2,
              labelPadding: [1, 3],
            },
            state: { selected: { lineWidth: 3, stroke: "#263c53" } },
          },
          edge: { style: { stroke: "#ccd5e2", lineWidth: 1, endArrow: false } },
          layout: {
            type: "d3-force",
            animation: true,
            collide: {
              radius: (n: { id?: string | number }) =>
                (assetTypes.find(
                  (t) => t.key === layoutTypes.current.get(String(n.id)),
                )?.size ?? 24) + 8,
            },
            link: {
              distance: (edge: {
                source?: string | { id?: string | number };
              }) => {
                const source =
                  typeof edge.source === "object"
                    ? String(edge.source.id)
                    : String(edge.source);
                return layoutTypes.current.get(source) === "root_domain"
                  ? 120
                  : 60;
              },
            },
            manyBody: {
              strength: (n: { id?: string | number }) =>
                layoutTypes.current.get(String(n.id)) === "endpoint" ||
                String(n.id).startsWith("fold:")
                  ? -60
                  : -200,
            },
          },
          behaviors: [
            { type: "drag-element-force", fixed: false },
            "drag-canvas",
            "zoom-canvas",
          ],
          plugins: [
            {
              type: "minimap",
              size: [160, 100],
              position: "right-bottom",
              containerStyle: {
                background: "#f0f2f7",
                border: "1px solid #d9e0e9",
                borderRadius: "7px",
              },
              maskStyle: {
                border: "1px solid #8191a4",
                background: "rgba(148,163,184,0.08)",
              },
            },
          ],
        });
        graphRef.current = graph;
        graph.on("node:click", (event: unknown) => {
          const key = String(
            (event as { target?: { id?: string } }).target?.id ?? "",
          );
          const group = current.current.groups.find((g) => g.id === key);
          if (group) setFold(group);
          else if (!key.startsWith("company:") && !key.startsWith("scope-root:")) {
            const node = current.current.nodes.find((n) => n.id === key);
            if (node) setSelected(node);
          }
        });
        void apply();
      })
      .catch((e) => {
        if (!disposed)
          setEngineError(
            e instanceof Error
              ? e.message
              : "Graph library could not be loaded.",
          );
      });
    let resizeTimer: ReturnType<typeof setTimeout> | undefined;
    const resize = new ResizeObserver(() => {
      if (!graph || graph.destroyed) return;
      graph.resize();
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (graph && !graph.destroyed && !disposed)
          void graph
            .fitView({}, false)
            .then(() => {
              if (graph && !graph.destroyed && graph.getZoom() > 1.5)
                return graph.zoomTo(1.5, false);
            })
            .catch(() => {
              /* The canvas may have unmounted during resize. */
            });
      }, 160);
    });
    if (container.current) resize.observe(container.current);
    return () => {
      disposed = true;
      resize.disconnect();
      clearTimeout(resizeTimer);
      applyRef.current = () => {};
      try {
        graph?.stopLayout();
      } catch {
        /* Layout may already be stopped. */
      }
      graph?.destroy();
      graphRef.current = null;
    };
  }, []);
  useEffect(() => applyRef.current(), [signature]);
  const coverage = resource.data?.coverage;
  return (
    <div
      className={`${styles.graphCard} ${styles.weaverGraphFrame} ${fullscreen ? styles.expandedGraph : ""}`}
    >
      <TaskError message={resource.error ?? engineError} />
      {resource.data && !resource.data.complete && (
        <div className={styles.graphNotice}>
          Partial graph · {resource.data.nodes.length}/
          {resource.data.total_nodes} assets loaded
          <TaskButton onClick={resource.loadMore} disabled={resource.loading}>
            Load more
          </TaskButton>
        </div>
      )}
      <div className={`${styles.graphCanvas} ${styles.forceCanvas}`}>
        <div
          ref={container}
          className={styles.forceSurface}
          aria-label="Asset coverage force graph"
        />
        <div ref={legend} className={`${styles.legend} ${styles.forceLegend}`}>
          <div className={styles.forceLegendHeading}>
            <strong>
              In scope {coverage?.in_scope ?? "—"} ·{" "}
              <span>Tested {coverage?.tested ?? "—"}</span>
            </strong>
            <div>
              <TaskButton
                onClick={resource.reload}
                disabled={resource.loading}
                aria-label="Refresh coverage graph"
              >
                <ArrowClockwiseIcon size={14} />
              </TaskButton>
              <TaskButton
                onClick={() => setFullscreen((v) => !v)}
                aria-label={fullscreen ? "Restore graph size" : "Expand graph"}
              >
                <ArrowsOutIcon size={14} />
              </TaskButton>
            </div>
          </div>
          <div>
            {assetTypes.map(({ key, name, Icon }) => (
              <span key={key}>
                <i
                  data-asset-icon={key}
                  className={styles.legendIcon}
                  style={{ background: nodeColors[key] }}
                >
                  <Icon size={11} />
                </i>
                {name}
              </span>
            ))}
            <i data-asset-icon="fold" className={styles.iconStencil}>
              <DotsThreeIcon size={12} />
            </i>
          </div>
          <div className={styles.coverageStates}>
            <span>
              <i style={{ background: "#16815c", borderRadius: "50%" }} />
              Tested
            </span>
            <span>
              <i style={{ background: "#94a1af", borderRadius: "50%" }} />
              Untested
            </span>
            <span>
              <i className={styles.contextDot} />
              Context / out of scope
            </span>
          </div>
          <small>
            Drag nodes · Scroll to zoom. “+” groups expand on click. Tested = a
            fact anchored in this task.
          </small>
        </div>
        {!visible.nodes.length && (
          <div className={styles.forceEmpty}>
            <TaskEmpty
              title={
                resource.loading
                  ? "Loading asset graph…"
                  : resource.error
                    ? "Graph unavailable"
                    : "No linked assets yet"
              }
            />
          </div>
        )}
        <div className={styles.graphControls}>
          <TaskButton
            aria-label="Zoom in coverage graph"
            onClick={() => void graphRef.current?.zoomBy(1.2)}
          >
            <PlusIcon size={15} />
          </TaskButton>
          <TaskButton
            aria-label="Zoom out coverage graph"
            onClick={() => void graphRef.current?.zoomBy(0.8)}
          >
            <MinusIcon size={15} />
          </TaskButton>
          <TaskButton
            aria-label="Fit coverage graph"
            onClick={() => {
              const graph = graphRef.current;
              if (graph)
                void graph.fitView({}, false).then(() => {
                  if (!graph.destroyed && graph.getZoom() > 1.5)
                    return graph.zoomTo(1.5, false);
                });
            }}
          >
            <CornersOutIcon size={15} />
          </TaskButton>
        </div>
        <span className={styles.canvasCaption}>
          {visible.nodes.filter((node) => !node.id.startsWith("company:") && !node.id.startsWith("scope-root:")).length} assets shown
          {visible.groups.length
            ? ` · ${visible.groups.length} collapsed groups`
            : ""}{" "}
          · Refreshes every 15s
        </span>
      </div>
      <GraphInspector
        id={id}
        node={selected}
        assets
        onClose={() => setSelected(null)}
      />
      <TaskDialog
        open={!!fold}
        onOpenChange={(open) => {
          if (!open) setFold(null);
        }}
        title={
          fold
            ? `${fold.hidden.length} more ${fold.kind.replaceAll("_", " ")} assets`
            : "Grouped assets"
        }
        description="These real assets are grouped to keep the graph readable."
        sheet
      >
        <div>
          {fold?.hidden.map((n) => (
            <button
              className={styles.referenceRow}
              key={n.id}
              onClick={() => {
                setFold(null);
                setSelected(n);
              }}
            >
              <strong>{n.label}</strong>
              <span>
                {n.tested ? "Tested" : n.in_scope ? "Untested" : "Context"} · #
                {n.id}
              </span>
            </button>
          ))}
        </div>
        <TaskButton
          onClick={() => {
            if (fold)
              setExpanded((values) => ({
                ...values,
                [fold.id]: (values[fold.id] ?? 20) + 20,
              }));
            setFold(null);
          }}
        >
          Show 20 more on graph
        </TaskButton>
      </TaskDialog>
    </div>
  );
}
