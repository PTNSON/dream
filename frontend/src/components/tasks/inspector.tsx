"use client";

import { Dialog, ErrorText, JsonBlock, MarkdownView, StatusPill } from "@/components/ui";
import { useTaskResource } from "@/lib/task-client";
import { dateTime, taskNodeTitle } from "@/lib/task-types";
import type { GraphNode } from "@/lib/task-graph";
import { kindLabel, nodeColors } from "./graph-shared";

const NODE_FACTS = ["kind", "state", "exposure_id", "owner", "priority", "blocked_reason", "evidence_version", "report_status"];

function RecordRow({ node, onClick }: { node: GraphNode; onClick: () => void }) {
  return (
    <button onClick={onClick} className="flex w-full items-center gap-2 rounded-md border border-border px-3 py-2 text-left text-sm hover:bg-muted/50">
      <span className="shrink-0 font-mono text-xs" style={{ color: nodeColors[node.kind] }}>
        {node.kind} #{node.id}
      </span>
      <span className="min-w-0 flex-1 truncate">{taskNodeTitle(node)}</span>
    </button>
  );
}

/** Side panel with the full record of an Exploitation Graph node. */
export function Inspector({
  id, node, onClose, members = [], onInspect,
}: {
  id: string;
  node: GraphNode | null;
  onClose: () => void;
  /** Records grouped under a digest node on the exploration canvas. */
  members?: GraphNode[];
  onInspect?: (node: GraphNode) => void;
}) {
  const record = useTaskResource<Record<string, unknown>>(node ? `/${id}/nodes/${node.id}` : null, 0);
  const payload = (record.data?.payload ?? {}) as Record<string, unknown>;
  const body = String(payload.detail ?? payload.description ?? (node?.kind === "digest" ? payload.body : undefined) ?? "");

  return (
    <Dialog
      open={Boolean(node)}
      onOpenChange={(open) => !open && onClose()}
      size="sheet"
      title={node ? `${kindLabel(node.kind)} #${node.id}` : "Node details"}
      description={`Exploitation Graph node #${node?.id ?? ""} · Recorded task data`}
    >
      <div className="space-y-4">
        <ErrorText message={record.error} />
        {node && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <StatusPill value={node.state} />
            <span>{dateTime(node.created_at)}</span>
          </div>
        )}
        {node && <p className="text-sm font-medium">{taskNodeTitle(node)}</p>}
        {record.loading && !record.data && <p className="text-sm text-muted-foreground">Loading record…</p>}
        {record.data && (
          <>
            <MarkdownView value={body} />
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-md border border-border p-3 text-sm">
              {NODE_FACTS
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
      </div>
    </Dialog>
  );
}
