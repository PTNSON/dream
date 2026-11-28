"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Eye, EyeOff, Search } from "lucide-react";
import { Button, Empty, ErrorText, Input, Pager, Select, StatusPill, Td, Th } from "@/components/ui";
import { systemRequest } from "@/lib/system-client";
import {
  ASSET_TYPE_LABELS, ASSET_TYPES, TEST_STATUSES, displayPath, exposureQuery, groupDrifts, riskBand,
  type Drift, type Exposure, type ExposureFilters, type ExposurePage, type Snapshot,
} from "@/lib/asm";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 50;
const BAND_STYLE = {
  high: "bg-red-600 text-white",
  medium: "bg-amber-400 text-amber-950",
  low: "bg-slate-100 text-slate-600",
};
const NO_FILTERS: ExposureFilters = { q: "", testStatus: "", assetType: "", tech: "", minScore: 0 };

function Score({ value, threshold }: { value: number; threshold: number }) {
  return (
    <span className={cn("inline-flex w-9 justify-center rounded px-1 py-0.5 font-mono text-xs font-semibold tabular-nums", BAND_STYLE[riskBand(value, threshold)])}>
      {value}
    </span>
  );
}

export function ExposureTable({ targetId, taskId, threshold, version, onChanged }: {
  targetId: string;
  taskId: string;
  threshold: number;
  version: number;
  onChanged: () => void;
}) {
  const [filters, setFilters] = useState<ExposureFilters>(NO_FILTERS);
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<ExposurePage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {  // debounce free-text search
    const t = window.setTimeout(() => setFilters((f) => (f.q === query ? f : { ...f, q: query })), 300);
    return () => window.clearTimeout(t);
  }, [query]);
  useEffect(() => setOffset(0), [filters, targetId, taskId]);
  useEffect(() => {
    const controller = new AbortController();
    systemRequest<ExposurePage>(`asm/exposures?${exposureQuery(targetId, taskId, filters, PAGE_SIZE, offset)}`, { signal: controller.signal })
      .then((p) => { setPage(p); setError(null); })
      .catch((e) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load exposures."); });
    return () => controller.abort();
  }, [targetId, taskId, filters, offset, version]);

  const set = (patch: Partial<ExposureFilters>) => setFilters((f) => ({ ...f, ...patch }));
  async function toggleIgnore(x: Exposure) {
    setBusy(x.id);
    try {
      await systemRequest(`asm/exposures/${x.id}`, {
        method: "PATCH", body: JSON.stringify({ test_status: x.test_status === "ignored" ? "untested" : "ignored" }),
      });
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update the exposure.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="flex min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
          <Input aria-label="Search path" className="pl-8" placeholder="Search path or URL" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <Select aria-label="Risk" value={String(filters.minScore)} onChange={(e) => set({ minScore: Number(e.target.value) })}
          options={[{ value: "0", label: "Any risk" }, { value: "40", label: "Score ≥ 40" }, { value: String(threshold), label: `High risk (≥ ${threshold})` }]} />
        <Select aria-label="Status" value={filters.testStatus} onChange={(e) => set({ testStatus: e.target.value })}
          options={[{ value: "", label: "Any status" }, ...TEST_STATUSES.map((s) => ({ value: s, label: s }))]} />
        <Select aria-label="Type" value={filters.assetType} onChange={(e) => set({ assetType: e.target.value })}
          options={[{ value: "", label: "Any type" }, ...ASSET_TYPES.map((t) => ({ value: t, label: ASSET_TYPE_LABELS[t] }))]} />
        <Select aria-label="Tech" value={filters.tech} onChange={(e) => set({ tech: e.target.value })}
          options={[{ value: "", label: "Any tech" }, ...(page?.tech ?? []).map((t) => ({ value: t, label: t }))]} />
      </div>
      <ErrorText message={error} />
      {page && !page.exposures.length ? (
        <Empty title="No exposures match">Run a scan, or clear the filters.</Empty>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto">
          <table className="w-full text-sm">
            <thead className="sticky top-0 z-10 border-b border-border bg-card">
              <tr><Th>Score</Th><Th>Method</Th><Th>Path</Th><Th>Type</Th><Th>Auth</Th><Th>Tech</Th><Th>Status</Th><Th>Findings</Th><Th>Source</Th><Th>Task</Th><Th /></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {page?.exposures.map((x) => (
                <tr key={x.id} className={cn("hover:bg-muted/40", x.test_status === "ignored" && "opacity-55")}>
                  <Td><span title={x.risk_factors.map((f) => `${f.factor} +${f.points}`).join("\n")}><Score value={x.exposure_score} threshold={threshold} /></span></Td>
                  <Td className="font-mono text-xs">{x.method}</Td>
                  <Td className="max-w-[360px]">
                    <span className="block truncate font-mono text-xs" title={x.identifier}>{displayPath(x.identifier)}</span>
                    {x.params.length > 0 && <span className="text-[11px] text-muted-foreground">params: {x.params.join(", ")}</span>}
                  </Td>
                  <Td className="whitespace-nowrap text-xs">{ASSET_TYPE_LABELS[x.asset_type]}</Td>
                  <Td className="text-xs">{x.auth_required === null ? "—" : x.auth_required ? "Required" : <span className="font-medium text-red-700">None</span>}</Td>
                  <Td className="max-w-[140px] truncate text-xs text-muted-foreground">{x.tech_stack.join(", ") || "—"}</Td>
                  <Td><StatusPill value={x.test_status} /></Td>
                  <Td className="text-center tabular-nums">{x.findings_count || "—"}</Td>
                  <Td className="whitespace-nowrap text-xs text-muted-foreground">{x.source === "agent_runtime" ? "Agent" : "Pre-scan"}</Td>
                  <Td className="whitespace-nowrap text-xs">
                    {x.exploration_id ? <Link className="text-brand hover:underline" href={`/tasks/${x.exploration_id}`} title={x.campaign_goal ?? ""}>#{x.exploration_id}</Link> : <span className="text-muted-foreground">manual</span>}
                  </Td>
                  <Td>
                    <Button size="icon" aria-label={x.test_status === "ignored" ? "Restore exposure" : "Ignore exposure"}
                      title={x.test_status === "ignored" ? "Restore (planner may test it again)" : "Ignore (planner skips it)"}
                      loading={busy === x.id} onClick={() => void toggleIgnore(x)}>
                      {x.test_status === "ignored" ? <Eye className="h-4 w-4" /> : <EyeOff className="h-4 w-4" />}
                    </Button>
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Pager more={!!page && offset + PAGE_SIZE < page.total} canPrevious={offset > 0}
        onPrevious={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))} onNext={() => setOffset((o) => o + PAGE_SIZE)}>
        {page ? `${page.total ? offset + 1 : 0}–${Math.min(offset + PAGE_SIZE, page.total)} of ${page.total}` : "Loading…"}
      </Pager>
    </div>
  );
}

const CHANGE_STYLE = { added: "text-emerald-700", removed: "text-red-700", changed: "text-amber-700" };

export function SnapshotDiff({ targetId, snapshots }: { targetId: string; snapshots: Snapshot[] }) {
  const usable = snapshots.filter((s) => s.status !== "running");
  const [snapshotId, setSnapshotId] = useState<string>("");
  const [drifts, setDrifts] = useState<Drift[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const selected = snapshotId || usable[0]?.id || "";

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    systemRequest<Drift[]>(`asm/targets/${targetId}/drifts?snapshot_id=${selected}`, { signal: controller.signal })
      .then((d) => { setDrifts(d); setError(null); })
      .catch((e) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load the diff."); });
    return () => controller.abort();
  }, [targetId, selected]);

  if (!usable.length) return <Empty title="No scans yet">Run a scan to record the first snapshot of this surface.</Empty>;
  const snap = usable.find((s) => s.id === selected);
  const groups = groupDrifts(drifts ?? []);
  return (
    <div className="space-y-4 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <Select aria-label="Snapshot" value={selected} onChange={(e) => setSnapshotId(e.target.value)}
          options={usable.map((s) => ({ value: s.id, label: `#${s.id} · ${new Date(s.finished_at ?? s.started_at).toLocaleString()} · ${s.profile}${s.exploration_id ? ` · task #${s.exploration_id}` : " · manual"}` }))} />
        {snap && <StatusPill value={snap.status} />}
        {snap && <span className="text-xs text-muted-foreground">{snap.surface_size} surfaces seen</span>}
      </div>
      {snap?.error && <p className="text-xs text-amber-800">Scan notes: {snap.error}</p>}
      <ErrorText message={error} />
      {drifts && !drifts.length ? (
        <Empty title="No drift">This scan saw the same surface as the one before it (or it is the first scan).</Empty>
      ) : (
        <div className="grid gap-4 lg:grid-cols-3">
          {(["added", "removed", "changed"] as const).map((change) => (
            <div key={change} className="min-w-0 rounded-md border border-border">
              <div className={cn("border-b border-border px-3 py-2 text-xs font-semibold uppercase tracking-wide", CHANGE_STYLE[change])}>
                {change} · {groups[change].length}
              </div>
              <ul className="max-h-[420px] divide-y divide-border overflow-auto">
                {groups[change].map((d) => (
                  <li key={d.id} className="flex items-center justify-between gap-2 px-3 py-1.5" title={d.identifier}>
                    <span className="truncate font-mono text-xs"><span className="text-muted-foreground">{d.method}</span> {displayPath(d.identifier)}</span>
                    <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                      {change === "changed" ? `${d.detail.from} → ${d.detail.to}` : d.detail.exposure_score}
                    </span>
                  </li>
                ))}
                {!groups[change].length && <li className="px-3 py-2 text-xs text-muted-foreground">None</li>}
              </ul>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
