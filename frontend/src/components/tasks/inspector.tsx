"use client";

import { useEffect, useState } from "react";
import { Dialog, ErrorText, JsonBlock, MarkdownView, Pager, StatusPill } from "@/components/ui";
import { useTaskResource } from "@/lib/task-client";
import { dateTime, taskNodeTitle } from "@/lib/task-types";
import type { GraphNode } from "@/lib/task-graph";
import { kindLabel, nodeColors } from "./graph-shared";

const NODE_FACTS = ["kind", "state", "owner", "priority", "blocked_reason", "evidence_version", "report_status"];
const ASSET_FACTS = ["type", "canonical_key", "in_scope", "tested", "context_only", "intent_count", "fact_count", "finding_count"];

function RecordRow({ node, onClick, showState }: { node: GraphNode; onClick: () => void; showState?: boolean }) {
  return (
    <button onClick={onClick} className="flex w-full items-center gap-2 rounded-md border border-border px-3 py-2 text-left text-sm hover:bg-muted/50">
      <span className="shrink-0 font-mono text-xs" style={{ color: nodeColors[node.kind] }}>
        {node.kind} #{node.id}
      </span>
      <span className="min-w-0 flex-1 truncate">{taskNodeTitle(node)}</span>
      {showState && <StatusPill value={node.state} />}
    </button>
  );
}

/** Side panel with the full record of an exploration node or a task asset. */
export function Inspector({
  id, node, assets, onClose, members = [], onInspect,
}: {
  id: string;
  node: GraphNode | null;
  assets: boolean;
  onClose: () => void;
  /** Records grouped under a digest node on the exploration canvas. */
  members?: GraphNode[];
  onInspect?: (node: GraphNode) => void;
}) {
  const [reference, setReference] = useState<GraphNode | null>(null);
  const [cursors, setCursors] = useState(["0"]);
  useEffect(() => {
    setReference(null);
    setCursors(["0"]);
  }, [node?.id]);
  const record = useTaskResource<Record<string, unknown>>(node ? `/${id}/${assets ? "assets" : "nodes"}/${node.id}` : null, 0);
  const references = useTaskResource<{ nodes?: GraphNode[]; has_more?: boolean; next_after_id?: string | null }>(
    node && assets ? `/${id}/assets/${node.id}/references?limit=100&after_id=${cursors.at(-1)}` : null,
    0,
  );
  const payload = (record.data?.payload ?? {}) as Record<string, unknown>;
  const body = String(
    payload.detail ?? payload.description ?? (node?.kind === "digest" ? payload.body : undefined) ?? (assets ? payload.summary ?? payload.text : undefined) ?? "",
  );

  return (
    <Dialog
      open={Boolean(node)}
      onOpenChange={(open) => !open && onClose()}
      size="sheet"
      title={node ? (assets ? taskNodeTitle(node) : `${kindLabel(node.kind)} #${node.id}`) : "Node details"}
      description={`${assets ? "Asset" : "Exploration node"} #${node?.id ?? ""} · Recorded task data`}
    >
      <div className="space-y-4">
        <ErrorText message={record.error} />
        {node && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <StatusPill value={assets ? (node.tested ? "Tested" : node.in_scope ? "In scope" : "Context") : node.state} />
            <span>{dateTime(node.created_at)}</span>
          </div>
        )}
        {node && !assets && <p className="text-sm font-medium">{taskNodeTitle(node)}</p>}
        {record.loading && !record.data && <p className="text-sm text-muted-foreground">Loading record…</p>}
        {record.data && (
          <>
            <MarkdownView value={body} />
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-md border border-border p-3 text-sm">
              {(assets ? ASSET_FACTS : NODE_FACTS)
                .filter((key) => record.data![key] != null)
                .map((key) => (
                  <div key={key} className="min-w-0">
                    <dt className="text-[11px] uppercase tracking-wide text-muted-foreground">{key.replaceAll("_", " ")}</dt>
                    <dd className="break-words">{String(record.data![key])}</dd>
                  </div>
                ))}
            </dl>
            <details>
              <summary className="cursor-pointer text-sm font-medium">Original record</summary>
              <div className="mt-2">
                <JsonBlock value={record.data} />
              </div>
            </details>
          </>
        )}
        {members.length > 0 && (
          <section className="space-y-1.5">
            <h3 className="text-sm font-semibold">{members.length} grouped records</h3>
            <p className="text-xs text-muted-foreground">Original records remain available. Connections on the canvas are grouped through this digest.</p>
            {members.map((m) => (
              <RecordRow key={m.id} node={m} onClick={() => onInspect?.(m)} />
            ))}
          </section>
        )}
        {assets && (
          <section className="space-y-1.5">
            <h3 className="text-sm font-semibold">Linked exploration records</h3>
            <ErrorText message={references.error} />
            {references.data?.nodes?.map((item) => (
              <RecordRow key={item.id} node={item} onClick={() => setReference(item)} showState />
            ))}
            {references.data && !references.data.nodes?.length && <p className="text-xs text-muted-foreground">No exploration records linked.</p>}
            <Pager
              more={references.data?.has_more ?? false}
              canPrevious={cursors.length > 1}
              loading={references.loading}
              onPrevious={() => setCursors((c) => c.slice(0, -1))}
              onNext={() => references.data?.next_after_id && setCursors((c) => [...c, references.data!.next_after_id!])}
            />
          </section>
        )}
      </div>
      {assets && <Inspector id={id} node={reference} assets={false} onClose={() => setReference(null)} />}
    </Dialog>
  );
}
