"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ChevronRight, Clock, Search } from "lucide-react";
import { toast } from "sonner";
import { parse, stringify } from "lossless-json";
import { Button, Card, Empty, ErrorText, Input, Pager, Select, StatusPill } from "@/components/ui";
import { systemRequest } from "@/lib/system-client";
import type { InterceptApproval, InterceptRuleInput } from "@/lib/system-types";
import { dateTime } from "@/lib/task-types";
import { cn } from "@/lib/utils";

type Detail = InterceptApproval & {
  tool_input: string;
  tool_result: string | null;
  tool_result_status: string | null;
  rule_snapshot: Pick<InterceptRuleInput, "action" | "priority" | "match_target" | "match_type" | "pattern"> | null;
};
const STATUSES = [
  { value: "all", label: "All decisions" },
  { value: "allowed", label: "Allowed" },
  { value: "denied", label: "Denied" },
  { value: "timeout", label: "Timed out" },
  { value: "cancelled", label: "Cancelled" },
];
const pretty = (text: string) => {
  try {
    return stringify(parse(text), null, 2) ?? text;
  } catch {
    return text;
  }
};
const origin = (r: InterceptApproval) => (r.task_id ? `Task #${r.task_id}` : "System") + (r.agent ? ` · ${r.agent}` : "");

export function GuardApprovals() {
  const [pending, setPending] = useState<InterceptApproval[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inflight = useRef(false);

  const loadPending = useCallback(async () => {
    if (inflight.current) return;
    inflight.current = true;
    try {
      setPending(await systemRequest<InterceptApproval[]>("intercept/approvals/pending"));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      inflight.current = false;
    }
  }, []);
  useEffect(() => {
    void loadPending();
    const t = window.setInterval(() => !document.hidden && void loadPending(), 3000);
    return () => window.clearInterval(t);
  }, [loadPending]);

  async function decide(record: InterceptApproval, action: "allow" | "deny") {
    setBusy(true);
    try {
      await systemRequest(`intercept/approvals/${record.id}/decide`, { method: "POST", body: JSON.stringify({ action }) });
      toast.success(action === "allow" ? "Tool call approved" : "Tool call denied");
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      await loadPending();
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <section className="space-y-2">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">Waiting for you</h2>
          {pending.length > 0 && <StatusPill value="pending" />}
        </div>
        <ErrorText message={error} />
        {pending.length ? (
          <div className="grid gap-3 lg:grid-cols-2">
            {pending.map((r) => (
              <PendingCard key={r.id} record={r} busy={busy} onDecide={decide} />
            ))}
          </div>
        ) : (
          <Card className="px-4 py-6 text-center text-sm text-muted-foreground">No tool call is waiting for a decision.</Card>
        )}
      </section>
      <History />
    </div>
  );
}

function PendingCard({ record, busy, onDecide }: { record: InterceptApproval; busy: boolean; onDecide: (r: InterceptApproval, a: "allow" | "deny") => void }) {
  const detail = useDetail(record);
  return (
    <Card className="flex flex-col gap-3 border-amber-200 bg-amber-50/40 p-4">
      <div className="flex items-center gap-2">
        <code className="font-mono text-sm font-semibold">{record.tool_name}</code>
        <span className="text-xs text-muted-foreground">{origin(record)}</span>
        {record.deadline && (
          <span className="ml-auto inline-flex items-center gap-1 text-[11px] text-amber-700" title={`Auto-decides at ${dateTime(record.deadline)}`}>
            <Clock className="h-3 w-3" /> {dateTime(record.deadline)}
          </span>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        Rule <span className="font-medium text-foreground">{record.rule_name}</span>
        {record.message ? ` — ${record.message}` : ""}
      </p>
      {detail?.tool_input && (
        <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-md bg-slate-900 px-3 py-2 font-mono text-[11px] text-slate-100">{pretty(detail.tool_input)}</pre>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="danger-outline" disabled={busy} onClick={() => onDecide(record, "deny")}>
          Deny
        </Button>
        <Button variant="primary" disabled={busy} onClick={() => onDecide(record, "allow")}>
          Approve
        </Button>
      </div>
    </Card>
  );
}

function History() {
  const [status, setStatus] = useState("all");
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [size, setSize] = useState(20);
  const [cursors, setCursors] = useState<string[]>([]);
  const [data, setData] = useState<{ items: InterceptApproval[]; next_before_id: string | null } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setSearch(query.trim()), 300);
    return () => window.clearTimeout(t);
  }, [query]);
  useEffect(() => setCursors([]), [status, search, size]);

  const before = cursors.at(-1);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    const params = new URLSearchParams({ limit: String(size) });
    if (before) params.set("before_id", before);
    if (status !== "all") params.set("status", status);
    if (search) params.set("q", search);
    systemRequest<{ items: InterceptApproval[]; next_before_id: string | null }>(`intercept/approvals/history?${params}`, { signal: controller.signal })
      .then((r) => {
        setData(r);
        setError(null);
      })
      .catch((e) => !controller.signal.aborted && setError((e as Error).message))
      .finally(() => !controller.signal.aborted && setLoading(false));
    return () => controller.abort();
  }, [status, search, size, before]);

  const rows = data?.items ?? [];
  return (
    <section className="space-y-2">
      <h2 className="text-sm font-semibold">Decision history</h2>
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Decision" value={status} onChange={(e) => setStatus(e.target.value)} options={STATUSES} />
        <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
          <Input aria-label="Search decisions" className="pl-9" maxLength={200} placeholder="Tool, agent, rule or task" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
      </div>
      <ErrorText message={error} />
      <Card className="overflow-hidden">
        {rows.length ? (
          <ul className="divide-y divide-border">
            {rows.map((r) => (
              <HistoryRow key={r.id} record={r} open={open === r.id} onToggle={() => setOpen(open === r.id ? null : r.id)} />
            ))}
          </ul>
        ) : (
          <Empty title={loading ? "Loading decisions…" : "No matching decisions"} />
        )}
        <Pager
          more={Boolean(data?.next_before_id)}
          canPrevious={cursors.length > 0}
          loading={loading}
          onPrevious={() => setCursors((c) => c.slice(0, -1))}
          onNext={() => data?.next_before_id && setCursors((c) => [...c, data.next_before_id!])}
        >
          <Select aria-label="Per page" className="h-7 text-xs" value={String(size)} onChange={(e) => setSize(Number(e.target.value))} options={[10, 20, 50].map((v) => ({ value: String(v), label: `${v} / page` }))} />
        </Pager>
      </Card>
    </section>
  );
}

function HistoryRow({ record, open, onToggle }: { record: InterceptApproval; open: boolean; onToggle: () => void }) {
  const detail = useDetail(open ? record : null);
  return (
    <li>
      <button onClick={onToggle} className="flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-muted/40">
        <ChevronRight className={cn("h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
        <code className="shrink-0 font-mono text-[13px] font-medium">{record.tool_name}</code>
        <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">
          {origin(record)} · {record.rule_name}
        </span>
        <StatusPill value={record.status} />
        <time className="hidden w-32 shrink-0 text-right text-[11px] text-muted-foreground sm:block">{dateTime(record.decided_at ?? record.created_at)}</time>
      </button>
      {open && (
        <div className="space-y-3 border-t border-border bg-muted/20 px-4 py-3">
          {record.message && <p className="text-xs text-muted-foreground">{record.message}</p>}
          {detail?.rule_snapshot && (
            <p className="text-xs text-muted-foreground">
              Matched {detail.rule_snapshot.match_target === "tool_name" ? "tool name" : "tool input"} {detail.rule_snapshot.match_type === "regex" ? "regex" : "contains"}{" "}
              <code className="font-mono text-foreground/80">{detail.rule_snapshot.pattern}</code>
            </p>
          )}
          {detail ? (
            <>
              <div>
                <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Tool input</p>
                <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-md bg-slate-900 px-3 py-2 font-mono text-[11px] text-slate-100">{pretty(detail.tool_input)}</pre>
              </div>
              <div>
                <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Tool result {detail.tool_result_status ? `· ${detail.tool_result_status}` : ""}</p>
                {detail.tool_result !== null ? (
                  <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-slate-50 px-3 py-2 font-mono text-[11px]">{pretty(detail.tool_result)}</pre>
                ) : (
                  <p className="text-xs text-muted-foreground">{record.effective_action === "deny" ? "Execution was blocked." : "No tool result recorded."}</p>
                )}
              </div>
            </>
          ) : (
            <p className="text-xs text-muted-foreground">Loading…</p>
          )}
          {record.rule_id && (
            <Link href="#rules" className="text-xs text-brand hover:underline">
              See the rule
            </Link>
          )}
        </div>
      )}
    </li>
  );
}

/** Fetch an approval's stored input/result when its row is open. */
function useDetail(record: InterceptApproval | null) {
  const [detail, setDetail] = useState<Detail | null>(null);
  useEffect(() => {
    setDetail(null);
    if (!record) return;
    const controller = new AbortController();
    systemRequest<Detail>(`intercept/approvals/${record.id}`, { signal: controller.signal })
      .then((d) => !controller.signal.aborted && setDetail(d))
      .catch(() => {});
    return () => controller.abort();
  }, [record]);
  return detail;
}
