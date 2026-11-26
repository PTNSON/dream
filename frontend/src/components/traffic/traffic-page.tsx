"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Link2, Radio, RefreshCw, Search, Server, SlidersHorizontal, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import { Button, Checkbox, Confirm, Empty, ErrorText, Input, Select } from "@/components/ui";
import type { Task } from "@/lib/task-types";
import { METHODS, STATUS_CLASSES, displayAuthority, exactAuthority, formatBytes, mime, pathOf, type Flow, type FlowDetail, type Host, type TrafficPage as Page } from "@/lib/traffic";
import { cn } from "@/lib/utils";
import { FlowPanel } from "./flow-detail";
import { HostsDialog, LinkDialog, ResendDialog } from "./dialogs";
import { MethodTag, STATUS_STYLE, StatusTag, readJson } from "./shared";

const SORTS = [
  { value: "time:desc", label: "Newest first" },
  { value: "time:asc", label: "Oldest first" },
  { value: "status:desc", label: "Status ↓" },
  { value: "status:asc", label: "Status ↑" },
  { value: "size:desc", label: "Largest response" },
  { value: "size:asc", label: "Smallest response" },
];

function useDebounced<T>(value: T, delay = 300) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), delay);
    return () => window.clearTimeout(t);
  }, [value, delay]);
  return v;
}
const timeShort = (value: string) => {
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleTimeString("en-GB", { hour12: false });
};

export function TrafficPage() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [taskId, setTaskId] = useState<string>("");
  const [query, setQuery] = useState("");
  const [host, setHost] = useState("");
  const [method, setMethod] = useState("");
  const [status, setStatus] = useState("");
  const [contains, setContains] = useState("");
  const [bodyText, setBodyText] = useState("");
  const [min, setMin] = useState("");
  const [max, setMax] = useState("");
  const [sort, setSort] = useState("time:desc");
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(50);
  const [version, setVersion] = useState(0);
  const [data, setData] = useState<Page | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hosts, setHosts] = useState<Host[] | null>(null);
  const [proxyOn, setProxyOn] = useState<boolean | null>(null);
  const [selected, setSelected] = useState<Flow | null>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [hostsOpen, setHostsOpen] = useState(false);
  const [removeHosts, setRemoveHosts] = useState<string[] | null>(null);
  const [removing, setRemoving] = useState(false);
  const [linking, setLinking] = useState(false);
  const [resend, setResend] = useState<FlowDetail | null>(null);

  const q = useDebounced(query);
  const hostQ = useDebounced(host);
  const containsQ = useDebounced(contains);
  const bodyQ = useDebounced(bodyText);
  const minQ = useDebounced(min);
  const maxQ = useDebounced(max);
  const [sortField, order] = sort.split(":");

  const filters = useMemo(() => {
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (hostQ) p.set("host", hostQ);
    if (containsQ) p.set("contains", containsQ);
    if (bodyQ) p.set("body_contains", bodyQ);
    if (method) p.set("method", method);
    if (status) p.set("status", status);
    if (minQ) p.set("resp_min", minQ);
    if (maxQ) p.set("resp_max", maxQ);
    return p;
  }, [q, hostQ, containsQ, bodyQ, method, status, minQ, maxQ]);

  useEffect(() => setPage(0), [filters, size, sort, taskId]);

  // Default to the newest task (the list comes newest first); "All tasks" if there is none.
  // Traffic is not fetched until this choice is made, so the page never flashes all-task data.
  const [ready, setReady] = useState(false);
  useEffect(() => {
    readJson<{ tasks: Task[] }>("/api/tasks?limit=100")
      .then((r) => {
        setTasks(r.tasks);
        if (r.tasks[0]) setTaskId(String(r.tasks[0].id));
      })
      .catch(() => setTasks([]))
      .finally(() => setReady(true));
    readJson<{ runtime?: { proxy_enabled: boolean } }>("/api/system/catalog")
      .then((r) => setProxyOn(r.runtime?.proxy_enabled ?? null))
      .catch(() => {});
  }, []);

  const url = useMemo(() => {
    const p = new URLSearchParams(filters);
    p.set("page", String(page));
    p.set("limit", String(size));
    p.set("sort", sortField);
    p.set("order", order);
    return taskId ? `/api/tasks/${taskId}/traffic?${p}` : `/api/system/traffic?${p}`;
  }, [filters, page, size, sortField, order, taskId]);

  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    setLoading(true);
    readJson<Page>(url, { signal: controller.signal })
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e) => !controller.signal.aborted && setError(e.message))
      .finally(() => !controller.signal.aborted && setLoading(false));
    return () => controller.abort();
  }, [url, version, ready]);

  // Only the first page refreshes itself, so paging through history stays stable.
  useEffect(() => {
    if (page !== 0) return;
    const t = window.setInterval(() => !document.hidden && setVersion((v) => v + 1), 5000);
    return () => window.clearInterval(t);
  }, [page]);

  const hostsUrl = taskId ? `/api/system/traffic/hosts?task_id=${taskId}` : "/api/system/traffic/hosts";
  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    readJson<{ hosts: Host[] }>(hostsUrl, { signal: controller.signal })
      .then((r) => setHosts((r.hosts ?? []).filter((h) => h.host)))
      .catch(() => {});
    return () => controller.abort();
  }, [hostsUrl, version, ready]);

  const rows = data?.traffic ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / size));
  const scope = taskId ? `task #${taskId}` : "all tasks";
  const advanced = [contains, bodyText, min, max].filter(Boolean).length;
  const topHosts = [...(hosts ?? [])].sort((a, b) => b.flows - a.flows).slice(0, 10);

  function changeTask(next: string) {
    setTaskId(next);
    setSelected(null);
    setChecked(new Set());
    setHost("");
  }
  function exportHar() {
    const p = new URLSearchParams(filters);
    if (taskId) p.set("task_id", taskId);
    window.location.assign(`/api/system/traffic/export?${p}`);
  }
  async function confirmRemove() {
    if (!removeHosts) return;
    setRemoving(true);
    try {
      const r = await readJson<{ deleted: number }>(hostsUrl, {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ hosts: removeHosts }),
      });
      toast.success(`Removed ${(r.deleted ?? 0).toLocaleString()} captured exchange${r.deleted === 1 ? "" : "s"}`);
      setRemoveHosts(null);
      setHostsOpen(false);
      setSelected(null);
      if (removeHosts.includes(host)) setHost("");
      setVersion((v) => v + 1);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setRemoving(false);
    }
  }
  const toggle = (id: string) =>
    setChecked((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Header */}
      <div className="space-y-3 border-b border-border bg-card px-6 pb-3 pt-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Traffic</h1>
            <p className="text-sm text-muted-foreground">HTTP exchanges recorded while agents worked.</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {proxyOn !== null && (
              <span
                className={cn("inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium", proxyOn ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500")}
                title={proxyOn ? "The task proxy records agent traffic" : "Proxy disabled; only tool-recorded exchanges are stored"}
              >
                <Radio className="h-3.5 w-3.5" /> Proxy {proxyOn ? "on" : "off"}
              </span>
            )}
            <Select
              aria-label="Task"
              className="max-w-[260px]"
              value={taskId}
              onChange={(e) => changeTask(e.target.value)}
              options={[{ value: "", label: "All tasks" }, ...tasks.map((t) => ({ value: String(t.id), label: `#${t.id} — ${t.goal.slice(0, 48)}` }))]}
            />
            <Button size="md" onClick={exportHar} title="Export HAR with the active filters">
              <Download className="h-4 w-4" /> HAR
            </Button>
            <Button size="icon" className="h-9 w-9" aria-label="Refresh" onClick={() => setVersion((v) => v + 1)}>
              <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
            </Button>
          </div>
        </div>

        {/* Filters */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[220px] flex-1 sm:max-w-sm">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input aria-label="Search traffic" className="pl-9" maxLength={200} placeholder="Search URL, headers or body" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
          <div className="flex rounded-md bg-slate-100 p-0.5" role="group" aria-label="Method">
            {["", ...METHODS].map((m) => (
              <button key={m || "any"} onClick={() => setMethod(m)} className={cn("rounded px-2 py-1 font-mono text-[11px] font-semibold", method === m ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}>
                {m || "ALL"}
              </button>
            ))}
          </div>
          <div className="flex gap-1" role="group" aria-label="Status class">
            {STATUS_CLASSES.map((s) => (
              <button
                key={s}
                onClick={() => setStatus(status === s ? "" : s)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-mono text-[11px] font-semibold ring-1 ring-inset transition-colors",
                  status === s ? STATUS_STYLE[s].chip : "bg-card text-muted-foreground ring-border hover:text-foreground",
                )}
              >
                <span className={cn("h-1.5 w-1.5 rounded-full", STATUS_STYLE[s].dot)} />
                {s}
              </button>
            ))}
          </div>
          <MoreFilters
            count={advanced}
            values={{ contains, bodyText, min, max }}
            set={{ setContains, setBodyText, setMin, setMax }}
          />
          <Select aria-label="Sort" className="ml-auto h-8 text-xs" value={sort} onChange={(e) => setSort(e.target.value)} options={SORTS} />
        </div>

        {/* Hosts */}
        <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
          <Server className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          <button onClick={() => setHost("")} className={cn("shrink-0 rounded-full px-2.5 py-1 text-xs", !host ? "bg-foreground text-background" : "bg-slate-100 text-muted-foreground hover:text-foreground")}>
            All hosts
          </button>
          {topHosts.map((h) => {
            const key = exactAuthority(h.host!, h.port);
            return (
              <button
                key={key}
                onClick={() => setHost(host === key ? "" : key)}
                className={cn("shrink-0 rounded-full px-2.5 py-1 font-mono text-xs", host === key ? "bg-foreground text-background" : "bg-slate-100 text-muted-foreground hover:text-foreground")}
              >
                {displayAuthority(h.host, h.port)} <span className="opacity-60">{h.flows.toLocaleString()}</span>
              </button>
            );
          })}
          {host && !topHosts.some((h) => exactAuthority(h.host!, h.port) === host) && (
            <span className="shrink-0 rounded-full bg-foreground px-2.5 py-1 font-mono text-xs text-background">{host}</span>
          )}
          <span className="flex-1" />
          {host && (
            <Button size="xs" variant="danger-outline" onClick={() => setRemoveHosts([host])} title={`Remove every saved exchange for ${host}`}>
              <Trash2 className="h-3 w-3" /> Remove host
            </Button>
          )}
          <Button size="xs" variant="ghost" onClick={() => setHostsOpen(true)}>
            Manage hosts{hosts ? ` (${hosts.length})` : ""}
          </Button>
        </div>
      </div>

      {taskId && checked.size > 0 && (
        <div className="flex items-center gap-3 border-b border-brand/20 bg-brand-subtle/60 px-6 py-2 text-sm">
          <span className="font-medium text-brand">{checked.size} selected</span>
          <Button size="xs" variant="primary" onClick={() => setLinking(true)}>
            <Link2 className="h-3 w-3" /> Link to finding
          </Button>
          <Button size="xs" variant="ghost" onClick={() => setChecked(new Set())}>
            Clear
          </Button>
        </div>
      )}
      <ErrorText message={error} />

      {/* List + detail */}
      <div className="flex min-h-0 flex-1">
        <section className={cn("flex min-h-0 flex-col border-r border-border bg-card", selected ? "w-[44%] min-w-[420px]" : "flex-1")}>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {rows.length ? (
              <ul className="divide-y divide-border/70">
                {rows.map((f) => (
                  <li
                    key={f.id}
                    onClick={() => setSelected(f)}
                    className={cn("group flex cursor-pointer items-center gap-3 px-4 py-2.5 transition-colors", selected?.id === f.id ? "bg-brand-subtle/50" : "hover:bg-muted/50")}
                  >
                    {taskId && (
                      <span onClick={(e) => e.stopPropagation()}>
                        <Checkbox checked={checked.has(f.id)} onChange={() => toggle(f.id)} label={<span className="sr-only">Select {f.method} {f.url}</span>} />
                      </span>
                    )}
                    <MethodTag method={f.method} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-mono text-[13px] text-foreground" title={f.url}>
                        {pathOf(f.url)}
                      </span>
                      <span className="block truncate text-[11px] text-muted-foreground">
                        {displayAuthority(f.host, f.port)}
                        {mime(f.content_type) ? ` · ${mime(f.content_type)}` : ""}
                        {!taskId ? ` · task #${f.task_id}` : ""}
                      </span>
                    </span>
                    <span className="w-14 shrink-0">
                      <StatusTag status={f.status} />
                    </span>
                    {!selected && <span className="w-20 shrink-0 text-right font-mono text-[11px] text-muted-foreground">{formatBytes(f.response_length ?? f.resp_len ?? 0)}</span>}
                    <time className="w-16 shrink-0 text-right font-mono text-[11px] text-muted-foreground" title={new Date(f.created_at).toLocaleString()}>
                      {timeShort(f.created_at)}
                    </time>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty title={loading && !data ? "Loading captured traffic…" : data ? "No captured traffic" : "Traffic unavailable"}>
                {data ? "No saved exchanges match the current filters." : undefined}
              </Empty>
            )}
          </div>
          <div className="flex items-center gap-3 border-t border-border px-4 py-2 text-xs text-muted-foreground">
            {taskId && rows.length > 0 && (
              <Checkbox
                checked={rows.every((f) => checked.has(f.id))}
                onChange={(v) => setChecked(v ? new Set(rows.map((f) => f.id)) : new Set())}
                label="Page"
              />
            )}
            <span className="tabular-nums">
              {total ? `${page * size + 1}–${page * size + rows.length}` : 0} of {total.toLocaleString()}
            </span>
            <span className="flex-1" />
            <Select aria-label="Rows per page" className="h-7 text-xs" value={String(size)} onChange={(e) => setSize(Number(e.target.value))} options={[25, 50, 100, 200].map((v) => ({ value: String(v), label: `${v} / page` }))} />
            <Button size="icon" className="h-7 w-7" aria-label="Previous page" disabled={page <= 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
              <ChevronLeft className="h-4 w-4" />
            </Button>
            <span className="tabular-nums">
              {page + 1}/{pages}
            </span>
            <Button size="icon" className="h-7 w-7" aria-label="Next page" disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>
              <ChevronRight className="h-4 w-4" />
            </Button>
          </div>
        </section>
        {selected && (
          <section className="min-w-0 flex-1 bg-card">
            <FlowPanel key={selected.id} flow={selected} showTask={!taskId} onClose={() => setSelected(null)} onResend={setResend} />
          </section>
        )}
      </div>

      {hostsOpen && hosts && <HostsDialog hosts={hosts} scope={scope} onClose={() => setHostsOpen(false)} onRemove={(keys) => setRemoveHosts(keys)} />}
      {linking && taskId && (
        <LinkDialog
          taskId={taskId}
          ids={[...checked]}
          onClose={() => setLinking(false)}
          onLinked={() => {
            setLinking(false);
            setChecked(new Set());
          }}
        />
      )}
      {resend && selected && <ResendDialog taskId={selected.task_id} flow={resend} onClose={() => setResend(null)} onSent={() => setVersion((v) => v + 1)} />}
      <Confirm
        open={Boolean(removeHosts)}
        onOpenChange={(v) => !v && !removing && setRemoveHosts(null)}
        title="Remove captured traffic?"
        description={`Remove every captured exchange for ${removeHosts?.length === 1 ? removeHosts[0] : `${removeHosts?.length ?? 0} hosts`} in ${scope}, regardless of other filters. Bytes pinned to findings remain available.`}
        confirmLabel="Remove"
        pending={removing}
        onConfirm={() => void confirmRemove()}
      />
    </div>
  );
}

function MoreFilters({
  count, values, set,
}: {
  count: number;
  values: { contains: string; bodyText: string; min: string; max: string };
  set: { setContains: (v: string) => void; setBodyText: (v: string) => void; setMin: (v: string) => void; setMax: (v: string) => void };
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  const reset = () => {
    set.setContains("");
    set.setBodyText("");
    set.setMin("");
    set.setMax("");
  };
  return (
    <div ref={box} className="relative" onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      <Button size="sm" onClick={() => setOpen((v) => !v)} className={cn(count && "border-brand text-brand")}>
        <SlidersHorizontal className="h-3.5 w-3.5" /> Filters{count ? ` · ${count}` : ""}
      </Button>
      {open && (
        <div className="absolute left-0 top-10 z-20 w-80 space-y-3 rounded-lg border border-border bg-card p-4 shadow-xl">
          <label className="block space-y-1 text-xs font-medium">
            URL contains
            <Input value={values.contains} maxLength={200} placeholder="/api/" onChange={(e) => set.setContains(e.target.value)} />
          </label>
          <label className="block space-y-1 text-xs font-medium">
            Header or body text
            <Input value={values.bodyText} maxLength={200} placeholder="Authorization" onChange={(e) => set.setBodyText(e.target.value)} />
          </label>
          <div className="space-y-1 text-xs font-medium">
            Response size (bytes)
            <div className="flex items-center gap-2">
              <Input type="number" min={0} aria-label="Minimum response bytes" placeholder="Min" value={values.min} onChange={(e) => set.setMin(e.target.value)} />
              <span className="text-muted-foreground">–</span>
              <Input type="number" min={0} aria-label="Maximum response bytes" placeholder="Max" value={values.max} onChange={(e) => set.setMax(e.target.value)} />
            </div>
          </div>
          {count > 0 && (
            <button onClick={reset} className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
              <X className="h-3 w-3" /> Clear these filters
            </button>
          )}
        </div>
      )}
    </div>
  );
}
