"use client";
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as Accordion from "@radix-ui/react-accordion";
import { CaretDownIcon } from "@phosphor-icons/react/dist/csr/CaretDown";
import {
  Background,
  Controls,
  Handle,
  MiniMap,
  MarkerType,
  Position,
  ReactFlow,
  useEdgesState,
  useNodesState,
  type Node as FlowNode,
  type NodeProps,
  type Edge as FlowEdge,
  type ReactFlowInstance,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { ArrowClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowClockwise";
import { ArrowsOutIcon } from "@phosphor-icons/react/dist/csr/ArrowsOut";
import { GlobeIcon } from "@phosphor-icons/react/dist/csr/Globe";
import { RadioIcon } from "@phosphor-icons/react/dist/csr/Radio";
import { HardDrivesIcon } from "@phosphor-icons/react/dist/csr/HardDrives";
import { GraphIcon } from "@phosphor-icons/react/dist/csr/Graph";
import { LinkIcon } from "@phosphor-icons/react/dist/csr/Link";
import { FlagIcon } from "@phosphor-icons/react/dist/csr/Flag";
import { TargetIcon } from "@phosphor-icons/react/dist/csr/Target";
import { CompassIcon } from "@phosphor-icons/react/dist/csr/Compass";
import { FlaskIcon } from "@phosphor-icons/react/dist/csr/Flask";
import { BugIcon } from "@phosphor-icons/react/dist/csr/Bug";
import { LightbulbIcon } from "@phosphor-icons/react/dist/csr/Lightbulb";
import { StackIcon } from "@phosphor-icons/react/dist/csr/Stack";
import { taskRequest, useTaskResource } from "@/lib/task-client";
import {
  readTaskGraph,
  type GraphData,
  type GraphNode,
  type GraphPage,
} from "@/lib/task-graph";
import { taskNodeTitle, dateTime } from "@/lib/task-types";
import {
  explorationView,
  foldExploration,
  explorationLayout,
  type ExplorationViewEdge,
} from "@/lib/task-exploration";
import {
  TaskButton,
  TaskDialog,
  TaskEmpty,
  TaskError,
  TaskStatus,
  TaskPager,
  TaskCheckbox,
} from "./task-ui";
import { RecordedJSON, TaskMarkdown } from "./task-panels";
import styles from "./workspace.module.css";

export const nodeColors: Record<string, string> = {
  begin: "#626d7b",
  goal: "#16815c",
  intent: "#3674ca",
  fact: "#bd7617",
  finding: "#cb475b",
  hint: "#8855bc",
  digest: "#188b8a",
  root_domain: "#725ac4",
  subdomain: "#3674ca",
  ip: "#4d8291",
  service: "#b5801e",
  endpoint: "#cb475b",
  company: "#667789",
  scope_root: "#64748b",
};
export function useTaskGraph(id: string, assets = false) {
  const [data, setData] = useState<GraphData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [version, setVersion] = useState(0);
  const [pages, setPages] = useState(4);
  useEffect(() => {
    const controller = new AbortController();
    let busy = false;
    const load = async () => {
      if (busy || controller.signal.aborted) return;
      busy = true;
      setLoading(true);
      try {
        const next = await readTaskGraph(
          (query) =>
            taskRequest<GraphPage>(
              `/${id}/${assets ? "asset-graph" : "graph"}?${query}`,
              { signal: controller.signal },
            ),
          pages,
        );
        if (!controller.signal.aborted) {
          setData(next);
          setError(null);
        }
      } catch (e) {
        if (!controller.signal.aborted)
          setError(e instanceof Error ? e.message : "Could not load graph.");
      } finally {
        busy = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    void load();
    const timer = setInterval(() => {
      if (!document.hidden) void load();
    }, 15000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [id, assets, version, pages]);
  return {
    data,
    error,
    loading,
    reload: () => setVersion((v) => v + 1),
    loadMore: () => setPages((v) => v + 4),
  };
}

type GraphCard = FlowNode<
  { record: GraphNode; assets: boolean; folded?: number },
  "record"
>;
const exploreIcons = {
  begin: FlagIcon,
  goal: TargetIcon,
  intent: CompassIcon,
  fact: FlaskIcon,
  finding: BugIcon,
  hint: LightbulbIcon,
  digest: StackIcon,
};
function RecordNode({ data }: NodeProps<GraphCard>) {
  const n = data.record,
    kind = data.assets ? (n.type ?? "asset") : n.kind;
  const color = nodeColors[kind] ?? "#626d7b";
  const Icon = exploreIcons[kind as keyof typeof exploreIcons] ?? FlagIcon;
  if (data.assets) {
    const Icon =
      kind === "endpoint"
        ? LinkIcon
        : kind === "service"
          ? RadioIcon
          : kind === "ip"
            ? HardDrivesIcon
            : kind === "subdomain"
              ? GraphIcon
              : GlobeIcon;
    return (
      <div className={styles.assetGraphNode}>
        <Handle
          type="target"
          position={Position.Left}
          style={{ left: 61, top: 28 }}
        />
        <div
          className={styles.assetCircle}
          data-tested={n.tested}
          data-context={n.context_only}
          style={{ backgroundColor: n.context_only ? "#8795a3" : color }}
        >
          <Icon size={24} weight="regular" />
        </div>
        <strong title={taskNodeTitle(n)}>{taskNodeTitle(n)}</strong>
        <small>
          {n.context_only
            ? "Context"
            : n.tested
              ? "Tested"
              : n.in_scope
                ? "Untested"
                : "Out of scope"}{" "}
          · #{n.id}
        </small>
        <Handle
          type="source"
          position={Position.Right}
          style={{ right: 61, top: 28 }}
        />
      </div>
    );
  }
  return (
    <div
      className={styles.exploreCard}
      data-live={kind === "intent" && n.state === "running"}
    >
      <Handle type="target" position={Position.Left} />
      <div className={styles.nodeTop}>
        <i style={{ background: color }}>
          <Icon size={15} weight="bold" />
        </i>
        <b>
          {kind === "begin" ? "Start" : kind[0].toUpperCase() + kind.slice(1)}
        </b>
        {Boolean(n.priority) && <small>P{n.priority}</small>}
      </div>
      <strong title={taskNodeTitle(n)}>
        {kind === "begin" && taskNodeTitle(n) === "begin"
          ? "Task entry point"
          : taskNodeTitle(n)}
      </strong>
      <div className={styles.nodeBottom}>
        {data.assets ? (
          <>
            <span
              className={styles.nodeDot}
              style={{
                background: n.tested
                  ? "#16815c"
                  : n.in_scope
                    ? "#b5801e"
                    : "#818994",
              }}
            />
            {n.context_only
              ? "Context"
              : n.tested
                ? "Tested"
                : n.in_scope
                  ? "Untested"
                  : "Out of scope"}
          </>
        ) : (
          <>
            <span className={styles.nodeState} data-state={n.state}>
              <i />
              {n.state === "done"
                ? "Completed"
                : n.state === "met"
                  ? "Achieved"
                  : n.state}
              {data.folded ? ` · ${data.folded} records` : ""}
            </span>
            <span>#{n.id}</span>
          </>
        )}
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const nodeTypes = { record: memo(RecordNode) };
const edgeColors: Record<string, string> = {
  spawns: "#18a884",
  derived_from: "#8272ee",
  yields: "#e9a439",
  proves: "#e5627b",
  contains: "#b2becb",
  task_context: "#9aa8b8",
};

export function GraphInspector({
  id,
  node,
  assets,
  onClose,
  members = [],
  onInspect,
}: {
  id: string;
  node: GraphNode | null;
  assets: boolean;
  onClose: () => void;
  members?: GraphNode[];
  onInspect?: (node: GraphNode) => void;
}) {
  const [reference, setReference] = useState<GraphNode | null>(null);
  const [referenceCursors, setReferenceCursors] = useState(["0"]);
  useEffect(() => {
    setReference(null);
    setReferenceCursors(["0"]);
  }, [node?.id]);
  const record = useTaskResource<Record<string, unknown>>(
    node ? `/${id}/${assets ? "assets" : "nodes"}/${node.id}` : null,
    0,
  );
  const references = useTaskResource<{
    references?: unknown[];
    nodes?: GraphNode[];
    has_more?: boolean;
    next_after_id?: string | null;
  }>(
    node && assets
      ? `/${id}/assets/${node.id}/references?limit=100&after_id=${referenceCursors.at(-1)}`
      : null,
    0,
  );
  return (
    <TaskDialog
      open={!!node}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={
        node
          ? assets
            ? taskNodeTitle(node)
            : `${node.kind === "begin" ? "Start" : node.kind[0].toUpperCase() + node.kind.slice(1)} #${node.id}`
          : "Node details"
      }
      description={`${assets ? "Asset" : "Exploration node"} #${node?.id ?? ""} · Recorded task data`}
      sheet
    >
      <TaskError message={record.error} />
      {record.loading && !record.data && <p>Loading record…</p>}
      {node && (
        <div className={styles.inspectorMeta}>
          <TaskStatus
            value={
              assets
                ? node.tested
                  ? "Tested"
                  : node.in_scope
                    ? "In scope"
                    : "Context"
                : node.state
            }
          />
          <span>{dateTime(node.created_at)}</span>
        </div>
      )}
      {node && !assets && (
        <p className={styles.inspectorSummary}>{taskNodeTitle(node)}</p>
      )}
      {record.data && (
        <>
          <TaskMarkdown
            value={String(
              (record.data.payload as Record<string, unknown>)?.detail ??
                (record.data.payload as Record<string, unknown>)?.description ??
                (node?.kind === "digest"
                  ? (record.data.payload as Record<string, unknown>)?.body
                  : undefined) ??
                (assets
                  ? ((record.data.payload as Record<string, unknown>)?.summary ??
                    (record.data.payload as Record<string, unknown>)?.text)
                  : undefined) ??
                "",
            )}
          />
          <dl className={styles.inspectorFacts}>
            {(assets
              ? [
                  "type",
                  "canonical_key",
                  "in_scope",
                  "tested",
                  "context_only",
                  "intent_count",
                  "fact_count",
                  "finding_count",
                ]
              : [
                  "kind",
                  "state",
                  "owner",
                  "priority",
                  "blocked_reason",
                  "evidence_version",
                  "report_status",
                ]
            )
              .filter((key) => record.data![key] != null)
              .map((key) => (
                <div key={key}>
                  <dt>{key.replaceAll("_", " ")}</dt>
                  <dd>{String(record.data![key])}</dd>
                </div>
              ))}
          </dl>
          <Accordion.Root type="single" collapsible>
            <Accordion.Item value="raw" className={styles.recordAccordion}>
              <Accordion.Header>
                <Accordion.Trigger className={styles.recordTrigger}>
                  Original record
                  <CaretDownIcon size={13} />
                </Accordion.Trigger>
              </Accordion.Header>
              <Accordion.Content>
                <RecordedJSON value={record.data} />
              </Accordion.Content>
            </Accordion.Item>
          </Accordion.Root>
        </>
      )}
      {members.length > 0 && (
        <section className={styles.digestMembers}>
          <h3 className={styles.smallHeading}>
            {members.length} grouped records
          </h3>
          <p className={styles.subtle}>
            Original records remain available. Connections on the canvas are
            grouped through this digest.
          </p>
          {members.map((member) => (
            <button
              key={member.id}
              className={styles.referenceRow}
              onClick={() => onInspect?.(member)}
            >
              <span style={{ color: nodeColors[member.kind] }}>
                {member.kind} #{member.id}
              </span>
              <strong>{taskNodeTitle(member)}</strong>
            </button>
          ))}
        </section>
      )}
      {assets && (
        <>
          <h3 className={styles.smallHeading}>Linked exploration records</h3>
          <TaskError message={references.error} />
          {references.data && (
            <>
              {references.data.nodes?.map((item) => (
                <button
                  key={item.id}
                  className={styles.referenceRow}
                  onClick={() => setReference(item)}
                >
                  <span style={{ color: nodeColors[item.kind] }}>
                    {item.kind} #{item.id}
                  </span>
                  <strong>{taskNodeTitle(item)}</strong>
                  <TaskStatus value={item.state} />
                </button>
              ))}
              {!references.data.nodes?.length && (
                <p className={styles.subtle}>No exploration records linked.</p>
              )}
              <TaskPager
                more={references.data.has_more ?? false}
                canPrevious={referenceCursors.length > 1}
                loading={references.loading}
                onPrevious={() => setReferenceCursors((c) => c.slice(0, -1))}
                onNext={() => {
                  if (references.data?.next_after_id)
                    setReferenceCursors((c) => [
                      ...c,
                      references.data!.next_after_id!,
                    ]);
                }}
              />
            </>
          )}
        </>
      )}
      {assets && (
        <GraphInspector
          id={id}
          node={reference}
          assets={false}
          onClose={() => setReference(null)}
        />
      )}
    </TaskDialog>
  );
}

export function TaskGraph({
  id,
  assets = false,
}: {
  id: string;
  assets?: boolean;
}) {
  const resource = useTaskGraph(id, assets);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [nodes, setNodes, onNodesChange] = useNodesState<GraphCard>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<FlowEdge>([]);
  const [expanded, setExpanded] = useState(false);
  const [showContext, setShowContext] = useState(true);
  const [foldHistory, setFoldHistory] = useState(true);
  const [flow, setFlow] = useState<ReactFlowInstance<
    GraphCard,
    FlowEdge
  > | null>(null);
  const placementMode = useRef("");
  const folded = useMemo(
    () =>
      foldExploration(
        resource.data?.nodes ?? [],
        resource.data?.edges ?? [],
        resource.data?.complete ?? false,
        !assets && foldHistory,
      ),
    [resource.data, foldHistory, assets],
  );
  const view = useMemo(
    () =>
      explorationView(
        folded.nodes,
        folded.edges,
        resource.data?.complete ?? false,
        showContext,
      ),
    [folded, resource.data?.complete, showContext],
  );
  const signature = resource.data
    ? JSON.stringify([
        view.nodes,
        view.edges,
        [...folded.members].map(([key, records]) => [key, records.length]),
      ])
    : "";
  const nodeColor = useCallback(
    (node: FlowNode) =>
      nodeColors[
        String((node.data.record as GraphNode)?.[assets ? "type" : "kind"])
      ] ?? "#84909c",
    [assets],
  );
  const graph = useMemo(() => {
    if (!signature) return null;
    const [records, links, counts] = JSON.parse(signature) as [
      GraphNode[],
      ExplorationViewEdge[],
      [string, number][],
    ];
    const memberCounts = new Map(counts);
    const layout = explorationLayout(records, links);
    return {
      nodes: records.map((record): GraphCard => {
        const p = layout.get(record.id)!;
        return {
          id: record.id,
          type: "record",
          ariaLabel: `${record.kind} #${record.id}. Press Enter for details.`,
          width: assets ? 180 : 252,
          height: 140,
          position: p,
          data: { record, assets, folded: memberCounts.get(record.id) ?? 0 },
        };
      }),
      edges: links.map(
        (edge): FlowEdge => ({
          id: JSON.stringify([edge.src, edge.dst, edge.rel]),
          source: edge.src,
          target: edge.dst,
          ariaLabel: `${edge.taskContext ? "Task context" : edge.rel}: ${edge.src} to ${edge.dst}`,
          style: {
            stroke: edgeColors[edge.rel] ?? "#a7b1bd",
            strokeWidth: edge.taskContext ? 1 : 1.7,
            strokeOpacity: edge.taskContext ? 0.35 : 0.65,
            strokeDasharray: edge.taskContext ? "5 5" : undefined,
          },
          type: "default",
          markerEnd: edge.taskContext
            ? undefined
            : {
                type: MarkerType.ArrowClosed,
                color: edgeColors[edge.rel] ?? "#a7b1bd",
                width: 12,
                height: 12,
              },
        }),
      ),
    };
  }, [signature, assets]);
  const fit = useCallback(() => {
    if (!flow) return;
    const duration = window.matchMedia("(prefers-reduced-motion: reduce)")
      .matches
      ? 0
      : 220;
    void flow.fitView({ padding: 0.16, maxZoom: 1, duration });
  }, [flow]);
  useEffect(() => {
    if (!graph) return;
    const mode = `${id}:${foldHistory}:${showContext}`;
    const reset = placementMode.current !== mode;
    placementMode.current = mode;
    setNodes((previous) => {
      const positions = new Map(
        previous.map((node) => [node.id, node.position]),
      );
      return graph.nodes.map((node) => ({
        ...node,
        position: reset
          ? node.position
          : (positions.get(node.id) ?? node.position),
      }));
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
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !selected) setExpanded(false);
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [expanded, selected]);
  const arrange = () => {
    if (!graph) return;
    setNodes(graph.nodes);
    requestAnimationFrame(() => requestAnimationFrame(fit));
  };
  return (
    <div
      className={`${styles.graphCard} ${styles.explorationFrame} ${expanded ? styles.expandedGraph : ""}`}
    >
      <div className={styles.explorationToolbar}>
        <div className={styles.explorationHeading}>
          <div>
            <strong>Exploration paths</strong>
            <span>
              {resource.data
                ? `${view.nodes.length} nodes · ${view.edges.length} connections`
                : "Loading graph…"}
              {folded.folded > 0 && ` · ${folded.folded} records grouped`}
            </span>
          </div>
          <div className={styles.graphActions}>
            <TaskButton
              onClick={arrange}
              disabled={!nodes.length}
              title="Arrange nodes from left to right"
            >
              <GraphIcon size={15} /> Arrange
            </TaskButton>
            <TaskButton
              onClick={fit}
              disabled={!nodes.length}
              title="Fit the complete graph in view"
            >
              <ArrowsOutIcon size={15} /> Fit view
            </TaskButton>
            <TaskButton
              onClick={resource.reload}
              disabled={resource.loading}
              aria-label="Refresh exploration graph"
            >
              <ArrowClockwiseIcon size={15} />
            </TaskButton>
            <TaskButton
              onClick={() => setExpanded((v) => !v)}
              aria-label={expanded ? "Restore graph size" : "Expand graph"}
            >
              <ArrowsOutIcon size={15} />
            </TaskButton>
          </div>
        </div>
        <div className={styles.explorationLegend} aria-label="Graph legend">
          {Object.entries(exploreIcons).map(([kind, Icon]) => (
            <span key={kind}>
              <i style={{ background: nodeColors[kind] }}>
                <Icon size={11} weight="bold" />
              </i>
              {kind === "begin"
                ? "Start"
                : kind[0].toUpperCase() + kind.slice(1)}
            </span>
          ))}
          <span className={styles.legendDivider} />
          {[
            ["spawns", "Derived"],
            ["derived_from", "Intent chain"],
            ["yields", "Output"],
            ["proves", "Proof"],
          ].map(([rel, label]) => (
            <span key={rel}>
              <i
                className={styles.edgeKey}
                style={{ background: edgeColors[rel] }}
              />
              {label}
            </span>
          ))}
        </div>
        <div className={styles.explorationOptions}>
          <TaskCheckbox
            checked={foldHistory}
            onCheckedChange={setFoldHistory}
            disabled={!resource.data?.complete}
            label="Group completed history"
          />
          <TaskCheckbox
            checked={showContext}
            onCheckedChange={setShowContext}
            label={
              <span title="Dashed lines show task membership, not recorded reasoning or proof.">
                Task context
              </span>
            }
          />
          <span>Drag nodes · Scroll to zoom · Select for details</span>
        </div>
      </div>
      <TaskError message={resource.error} />
      {resource.data && !resource.data.complete && (
        <div className={styles.graphNotice}>
          Partial graph · Load the remaining records to group history.
          <TaskButton onClick={resource.loadMore} disabled={resource.loading}>
            Load more graph data
          </TaskButton>
        </div>
      )}
      <div
        className={styles.graphCanvas}
        role="region"
        aria-label="Exploration graph"
      >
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
              const node = nodes.find((item) => item.id === element?.getAttribute("data-id"));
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
            <Background gap={22} size={0.8} color="#cbd3dd" />
            <Controls showInteractive={false} />
            <MiniMap
              nodeColor={nodeColor}
              pannable
              zoomable
              nodeBorderRadius={4}
              maskColor="rgba(148,163,184,.12)"
            />
          </ReactFlow>
        ) : (
          <TaskEmpty
            title={
              resource.error
                ? "Graph unavailable"
                : resource.loading
                  ? "Loading graph…"
                  : "No graph records yet"
            }
          >
            Nodes and connections appear as the engine records its work.
          </TaskEmpty>
        )}
      </div>
      <GraphInspector
        id={id}
        node={selected}
        assets={assets}
        onClose={() => setSelected(null)}
        members={selected ? (folded.members.get(selected.id) ?? []) : []}
        onInspect={setSelected}
      />
    </div>
  );
}
