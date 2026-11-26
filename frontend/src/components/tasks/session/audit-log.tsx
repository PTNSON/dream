"use client";

import { useEffect, useRef, useState } from "react";
import { Button, Checkbox, Dialog, Empty, ErrorText, JsonBlock, MarkdownView, Select, StatusPill } from "@/components/ui";
import { useTaskPages } from "@/lib/task-client";
import { dateTime, type AgentEvent } from "@/lib/task-types";
import { recordedText } from "@/lib/task-records";

const FILTERS = [
  { value: "all", label: "All events" },
  { value: "model", label: "Model calls" },
  { value: "tool", label: "Tool calls" },
  { value: "error", label: "Errors" },
];

/** Every recorded model/tool event of the task, oldest first, appended as it arrives. */
export function AuditLog({ id }: { id: string }) {
  const events = useTaskPages<AgentEvent>(`/${id}/history?limit=100`, "events");
  const [kind, setKind] = useState("all");
  const [follow, setFollow] = useState(true);
  const [selected, setSelected] = useState<AgentEvent | null>(null);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (follow && list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [events.rows.length, kind, follow]);
  const visible = events.rows.filter(
    (e) =>
      kind === "all" ||
      (kind === "tool" ? e.kind.startsWith("tool_") : kind === "model" ? e.kind.startsWith("model_") : e.kind.includes("error")),
  );
  return (
    <section className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-3 border-b border-border px-4 py-2">
        <strong className="text-sm">System events · Audit history</strong>
        <Select aria-label="Event type" className="h-8 text-xs" value={kind} onChange={(e) => setKind(e.target.value)} options={FILTERS} />
        <span className="ml-auto text-xs text-muted-foreground">
          {events.rows.length} loaded · {events.more ? "More history available" : "Updates every 5s"}
        </span>
      </div>
      <ErrorText message={events.error} />
      <div ref={list} className="min-h-0 flex-1 overflow-y-auto">
        <table className="w-full text-sm">
          <tbody>
            {visible.map((event) => (
              <tr key={event.id} className="border-b border-border/70 hover:bg-muted/50">
                <td className="w-36 px-4 py-2">
                  <StatusPill value={event.kind} />
                </td>
                <td className="px-2 py-2">
                  <div className="font-medium">{event.tool_name ?? event.name ?? event.agent ?? "Agent"}</div>
                  <div className="text-[11px] text-muted-foreground">
                    Session #{event.session_id} · Event #{event.id}
                  </div>
                </td>
                <td className="whitespace-nowrap px-2 py-2 text-xs text-muted-foreground">{dateTime(event.created_at)}</td>
                <td className="px-4 py-2 text-right">
                  <Button size="xs" onClick={() => setSelected(event)}>
                    View record
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!visible.length && (
          <Empty title={events.loading ? "Loading activity…" : events.error ? "Activity unavailable" : "No matching activity"}>
            Recorded model and tool events will appear here.
          </Empty>
        )}
        {events.more && (
          <div className="flex justify-center p-3">
            <Button size="xs" disabled={events.loading} onClick={events.loadMore}>
              Load more history
            </Button>
          </div>
        )}
      </div>
      <div className="border-t border-border px-4 py-2 text-xs">
        <Checkbox checked={follow} onChange={setFollow} label="Follow latest" />
      </div>
      <Dialog
        open={Boolean(selected)}
        onOpenChange={(v) => !v && setSelected(null)}
        size="sheet"
        title={selected ? `${selected.tool_name ?? selected.name ?? selected.kind} · #${selected.id}` : "Event record"}
        description="Original recorded data for this model or tool event."
      >
        {selected && (
          <div className="space-y-3">
            <p className="text-xs text-muted-foreground">
              {dateTime(selected.created_at)} · Session #{selected.session_id}
            </p>
            {recordedText(selected) && (
              <div>
                <h3 className="mb-1 text-sm font-semibold">Recorded output</h3>
                <MarkdownView value={recordedText(selected)} />
              </div>
            )}
            <JsonBlock value={selected.data} />
          </div>
        )}
      </Dialog>
    </section>
  );
}
