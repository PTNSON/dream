"use client";

import { useEffect, useMemo, useState } from "react";
import { Button, Card, Dialog, Empty, ErrorText, JsonBlock, MarkdownView, SeverityBadge, StatusPill, Td, Th } from "@/components/ui";
import { taskRequest, useTaskResource } from "@/lib/task-client";
import { dateTime, taskNodeSeverity, taskNodeTitle, type Node, type PageInfo } from "@/lib/task-types";
import { cn } from "@/lib/utils";

const RANK: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };

type Evidence = { id: string; position: number; source_kind: string; source_id: string; role: string; note: string; summary: Record<string, unknown> };

const MAX_PAGES = 30; // up to 3,000 findings counted

/** Every finding of the task (paged reads), refreshed every 10s. */
function useAllFindings(id: string) {
  const [nodes, setNodes] = useState<Node[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [truncated, setTruncated] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let busy = false;
    const load = async () => {
      if (busy) return;
      busy = true;
      try {
        const all: Node[] = [];
        let after = "0";
        let more = true;
        for (let i = 0; i < MAX_PAGES && more; i++) {
          const page = await taskRequest<PageInfo & { nodes: Node[] }>(`/${id}/nodes?kind=finding&limit=100&after_id=${after}`, { signal: controller.signal });
          all.push(...page.nodes);
          more = page.has_more && Boolean(page.next_after_id);
          after = page.next_after_id ?? after;
        }
        if (controller.signal.aborted) return;
        setNodes(all);
        setTruncated(more);
        setError(null);
      } catch (e) {
        if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load findings.");
      } finally {
        busy = false;
      }
    };
    void load();
    const timer = window.setInterval(() => !document.hidden && void load(), 10000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [id]);
  return { nodes, error, truncated };
}

const LEVELS = [
  { key: "critical", label: "Critical", bar: "bg-red-600", ring: "ring-red-300", text: "text-red-700", soft: "bg-red-50" },
  { key: "high", label: "High", bar: "bg-orange-500", ring: "ring-orange-300", text: "text-orange-700", soft: "bg-orange-50" },
  { key: "medium", label: "Medium", bar: "bg-amber-400", ring: "ring-amber-300", text: "text-amber-700", soft: "bg-amber-50" },
  { key: "low", label: "Low", bar: "bg-blue-500", ring: "ring-blue-300", text: "text-blue-700", soft: "bg-blue-50" },
  { key: "other", label: "Info / unrated", bar: "bg-slate-300", ring: "ring-slate-300", text: "text-slate-600", soft: "bg-slate-50" },
] as const;
type Level = (typeof LEVELS)[number]["key"];
const levelOf = (node: Node): Level => {
  const s = taskNodeSeverity(node).toLowerCase();
  return s === "critical" || s === "high" || s === "medium" || s === "low" ? s : "other";
};

export function TaskFindings({ id }: { id: string }) {
  const [selected, setSelected] = useState<Node | null>(null);
  const [level, setLevel] = useState<Level | null>(null);
  const { nodes, error, truncated } = useAllFindings(id);

  const counts = useMemo(() => {
    const c = Object.fromEntries(LEVELS.map((l) => [l.key, { total: 0, confirmed: 0 }])) as Record<Level, { total: number; confirmed: number }>;
    for (const n of nodes ?? []) {
      const k = levelOf(n);
      c[k].total++;
      if (n.state === "confirmed") c[k].confirmed++;
    }
    return c;
  }, [nodes]);
  const total = nodes?.length ?? 0;
  const confirmed = (nodes ?? []).filter((n) => n.state === "confirmed").length;

  const rows = useMemo(
    () =>
      [...(nodes ?? [])]
        .filter((n) => !level || levelOf(n) === level)
        .sort((a, b) => (RANK[taskNodeSeverity(a).toLowerCase()] ?? 5) - (RANK[taskNodeSeverity(b).toLowerCase()] ?? 5) || Number(b.id) - Number(a.id)),
    [nodes, level],
  );

  return (
    <div className="mx-auto max-w-[1200px] space-y-4">
      {/* Severity summary */}
      <Card className="p-4">
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          <div className="flex items-baseline gap-2">
            <span className="text-2xl font-semibold tabular-nums">{nodes ? total : "—"}</span>
            <span className="text-sm text-muted-foreground">findings · {confirmed} confirmed</span>
          </div>
          {level && (
            <button className="text-xs text-brand hover:underline" onClick={() => setLevel(null)}>
              Show all severities
            </button>
          )}
        </div>
        <div className="mb-4 flex h-2 overflow-hidden rounded-full bg-slate-100" aria-hidden>
          {LEVELS.map((l) => (total ? <span key={l.key} className={l.bar} style={{ width: `${(counts[l.key].total / total) * 100}%` }} /> : null))}
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
          {LEVELS.map((l) => {
            const c = counts[l.key];
            const active = level === l.key;
            return (
              <button
                key={l.key}
                type="button"
                aria-pressed={active}
                onClick={() => setLevel(active ? null : l.key)}
                className={cn(
                  "rounded-lg border px-3 py-2.5 text-left transition-shadow",
                  active ? `border-transparent ring-2 ${l.ring} ${l.soft}` : "border-border hover:bg-muted/40",
                  !c.total && !active && "opacity-60",
                )}
              >
                <div className="flex items-center gap-1.5">
                  <span className={cn("h-2 w-2 rounded-full", l.bar)} />
                  <span className={cn("text-xs font-medium", l.text)}>{l.label}</span>
                </div>
                <div className="mt-1 text-2xl font-semibold tabular-nums">{c.total}</div>
                <div className="text-[11px] text-muted-foreground">{c.confirmed} confirmed</div>
              </button>
            );
          })}
        </div>
        {truncated && <p className="mt-2 text-[11px] text-muted-foreground">Counts cover the first {MAX_PAGES * 100} findings.</p>}
      </Card>

    <Card className="overflow-hidden">
      <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
        <h2 className="text-sm font-semibold">{level ? `${LEVELS.find((l) => l.key === level)!.label} findings` : "All findings"}</h2>
        <span className="text-xs text-muted-foreground">{rows.length} shown · Includes unconfirmed findings · Sorted by severity</span>
      </div>
      <ErrorText message={error} />
      {rows.length > 0 && (
        <table className="w-full text-sm">
          <thead className="border-b border-border bg-muted/60">
            <tr>
              <Th className="w-24 pl-4">Severity</Th>
              <Th>Finding</Th>
              <Th>State</Th>
              <Th>Reported</Th>
              <Th className="pr-4 text-right" />
            </tr>
          </thead>
          <tbody>
            {rows.map((node) => (
              <tr key={node.id} className="border-b border-border/70 last:border-0 hover:bg-muted/50">
                <Td className="pl-4">
                  <SeverityBadge severity={taskNodeSeverity(node)} />
                </Td>
                <Td>
                  <button className="text-left font-medium hover:text-brand" onClick={() => setSelected(node)}>
                    {taskNodeTitle(node)}
                  </button>
                  <div className="font-mono text-[11px] text-muted-foreground">#{node.id}</div>
                </Td>
                <Td>
                  <StatusPill value={node.state} />
                </Td>
                <Td className="whitespace-nowrap text-xs text-muted-foreground">{dateTime(node.created_at)}</Td>
                <Td className="pr-4 text-right">
                  <Button size="xs" onClick={() => setSelected(node)}>
                    View evidence
                  </Button>
                </Td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {!rows.length && (
        <Empty title={!nodes ? (error ? "Findings unavailable" : "Loading findings…") : level ? "No findings at this severity" : "No findings recorded"}>
          Findings and their bound evidence appear here as agents investigate.
        </Empty>
      )}
      <Dialog
        open={Boolean(selected)}
        onOpenChange={(v) => !v && setSelected(null)}
        size="sheet"
        title={selected ? taskNodeTitle(selected) : "Finding"}
        description="Review the result, its confirmation state and saved evidence."
      >
        {selected && <FindingDetail key={selected.id} id={id} node={selected} />}
      </Dialog>
    </Card>
    </div>
  );
}

function FindingDetail({ id, node }: { id: string; node: Node }) {
  const detail = useTaskResource<Node>(`/${id}/nodes/${node.id}`, 0);
  const payload = detail.data?.payload ?? node.payload ?? {};
  const [position, setPosition] = useState(-1);
  const [binding, setBinding] = useState<string | null>(null);
  const data = useTaskResource<{ bindings: Evidence[]; has_more: boolean; next_after_position: number | null; report_status?: string }>(
    `/${id}/findings/${node.id}/evidence?limit=25&after_position=${position}`,
    0,
  );
  const content = useTaskResource<unknown>(binding ? `/${id}/findings/${node.id}/evidence/${binding}` : null, 0);
  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2">
        <SeverityBadge severity={taskNodeSeverity(node)} />
        <StatusPill value={node.state} />
        <span className="font-mono text-xs text-muted-foreground">#{node.id}</span>
      </div>
      <MarkdownView value={String(payload.detail ?? payload.description ?? "")} />
      <section className="space-y-2">
        <h3 className="text-sm font-semibold">Recorded finding</h3>
        <ErrorText message={detail.error} />
        {detail.loading && !detail.data ? <p className="text-sm text-muted-foreground">Loading finding record…</p> : <JsonBlock value={payload} />}
      </section>
      <section className="space-y-2">
        <h3 className="text-sm font-semibold">Bound evidence</h3>
        <ErrorText message={data.error} />
        {data.data?.report_status && <p className="text-xs text-muted-foreground">Report: {data.data.report_status}</p>}
        {data.data?.bindings.map((item) => (
          <div key={item.id} className={`flex items-start gap-3 rounded-md border px-3 py-2 ${binding === item.id ? "border-brand bg-brand-subtle/40" : "border-border"}`}>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">
                {item.source_kind} #{item.source_id} · {item.role}
              </p>
              <p className="break-words text-xs text-muted-foreground">{item.note || JSON.stringify(item.summary)}</p>
            </div>
            <Button size="xs" onClick={() => setBinding(item.id)}>
              Inspect
            </Button>
          </div>
        ))}
        {!data.data?.bindings.length && <p className="text-sm text-muted-foreground">{data.loading ? "Loading evidence…" : "No bound evidence on this page."}</p>}
        {data.data?.has_more && (
          <Button size="xs" onClick={() => setPosition(data.data!.next_after_position!)}>
            Next evidence page
          </Button>
        )}
        <ErrorText message={content.error} />
        {Boolean(content.data) && <JsonBlock value={content.data} />}
      </section>
    </div>
  );
}
