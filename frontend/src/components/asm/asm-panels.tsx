"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, Eye, EyeOff, Search, ShieldAlert } from "lucide-react";
import { Button, Dialog, Empty, ErrorText, Input, Pager, Select, SeverityBadge, StatusPill, Td, Th } from "@/components/ui";
import { systemRequest } from "@/lib/system-client";
import {
  ASSET_TYPE_LABELS, ASSET_TYPES, TEST_STATUSES, capitalize, displayPath, exposureQuery, formatRiskFactor, groupDrifts, riskBand, worstSeverity,
  type Drift, type Exposure, type ExposureFilters, type ExposurePage, type Snapshot,
} from "@/lib/asm";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 50;
const BAND_STYLE = {
  high: "bg-red-600 text-white",
  medium: "bg-amber-400 text-amber-950",
  low: "bg-slate-100 text-slate-600",
};
const NO_FILTERS: ExposureFilters = { q: "", testStatus: "", assetType: "", tech: "", taskId: "", minScore: 0, hasSignal: false };
const SIGNAL_STYLE: Record<string, string> = {
  critical: "bg-red-600 text-white", high: "bg-red-100 text-red-800", medium: "bg-amber-100 text-amber-900",
  low: "bg-slate-100 text-slate-700", info: "bg-slate-100 text-slate-600",
};

function Signals({ x, onOpen }: { x: Exposure; onOpen: () => void }) {
  const worst = worstSeverity(x.signals);
  if (!worst || !x.signals) return <span className="text-muted-foreground">—</span>;
  const detail = x.signals.map((s) => `${capitalize(s.tool)} · ${capitalize(s.severity)} · ${s.name || s.id}`).join("\n");
  return (
    <button
      type="button"
      onClick={(e) => { e.stopPropagation(); onOpen(); }}
      className={cn(
        "inline-flex cursor-pointer items-center gap-1 whitespace-nowrap rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ring-black/10 transition hover:brightness-95",
        SIGNAL_STYLE[worst],
      )}
      title={`Click to inspect scanner signals\n${detail}`}
    >
      <span>{x.signals.length} · {capitalize(worst)}</span>
    </button>
  );
}

function Score({ value, threshold }: { value: number; threshold: number }) {
  return (
    <span className={cn("inline-flex w-9 justify-center rounded px-1 py-0.5 font-mono text-xs font-semibold tabular-nums", BAND_STYLE[riskBand(value, threshold)])}>
      {value}
    </span>
  );
}

function ExposureDetailDialog({ x, threshold, busy, onClose, onToggleIgnore }: {
  x: Exposure | null;
  threshold: number;
  busy: boolean;
  onClose: () => void;
  onToggleIgnore: (x: Exposure) => void;
}) {
  if (!x) return null;
  const signals = x.signals ?? [];
  const hygiene = x.hygiene ?? [];
  return (
    <Dialog
      open={Boolean(x)}
      onOpenChange={(v) => !v && onClose()}
      size="sheet"
      title={
        <div className="flex flex-wrap items-center gap-2">
          <Score value={x.exposure_score} threshold={threshold} />
          <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{x.method}</span>
          <span className="break-all font-mono text-sm">{displayPath(x.identifier)}</span>
        </div>
      }
      description={
        <span className="break-all font-mono text-xs">{x.identifier}</span>
      }
    >
      <div className="space-y-5">
        <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-muted/30 p-3.5 text-sm sm:grid-cols-3">
          <div>
            <p className="text-xs text-muted-foreground">Status</p>
            <div className="mt-1"><StatusPill value={x.test_status} /></div>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Type</p>
            <p className="mt-1 font-medium">{ASSET_TYPE_LABELS[x.asset_type]}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Auth</p>
            <p className={cn("mt-1 font-medium", x.auth_required === false && "text-red-700")}>
              {x.auth_required === null ? "Unknown" : x.auth_required ? "Required" : "None"}
            </p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Tech stack</p>
            <p className="mt-1 font-medium">{x.tech_stack.join(", ") || "—"}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Source</p>
            <p className="mt-1 font-medium">{x.source === "agent_runtime" ? "Agent" : "Pre-scan"}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Task</p>
            <p className="mt-1 font-medium">
              {x.exploration_id ? (
                <Link className="text-brand hover:underline" href={`/tasks/${x.exploration_id}`}>#{x.exploration_id}</Link>
              ) : "Manual"}
            </p>
          </div>
        </div>

        <section className="space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold">
              <ShieldAlert className="h-4 w-4 text-amber-600" />
              Scanner Signals ({signals.length})
            </h3>
            <span className="text-xs text-muted-foreground">Unconfirmed candidates · verified by agent</span>
          </div>
          {signals.length === 0 ? (
            <p className="rounded-lg border border-dashed border-border p-3 text-xs text-muted-foreground">
              No scanner signals recorded on this exposure.
            </p>
          ) : (
            <ul className="space-y-2">
              {signals.map((s, idx) => (
                <li key={`${s.tool}-${s.id}-${idx}`} className="rounded-lg border border-border bg-card p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <SeverityBadge severity={s.severity} />
                      <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                        {s.tool}
                      </span>
                      <span className="text-sm font-medium">{s.name || s.id}</span>
                    </div>
                    <span className="font-mono text-[11px] text-muted-foreground">{s.id}</span>
                  </div>
                  {s.matched_url && (
                    <p className="mt-2 break-all rounded bg-muted/60 px-2.5 py-1.5 font-mono text-xs text-foreground">
                      {s.matched_url}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="space-y-2.5">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold">
            <AlertTriangle className="h-4 w-4 text-muted-foreground" />
            Risk Score Breakdown ({x.exposure_score} / 100)
          </h3>
          {x.risk_factors.length === 0 ? (
            <p className="rounded-lg border border-dashed border-border p-3 text-xs text-muted-foreground">No risk factors recorded.</p>
          ) : (
            <div className="overflow-hidden rounded-lg border border-border">
              <table className="w-full text-xs">
                <tbody className="divide-y divide-border">
                  {x.risk_factors.map((f, idx) => (
                    <tr key={`${f.factor}-${idx}`} className="bg-card">
                      <td className="px-3 py-2 font-medium">{formatRiskFactor(f.factor)}</td>
                      <td className="px-3 py-2 text-right font-mono font-semibold text-red-700">+{f.points}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {x.params.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold">Parameters ({x.params.length})</h3>
            <div className="flex flex-wrap gap-1.5">
              {x.params.map((p) => (
                <span key={p} className="rounded-md border border-border bg-muted/50 px-2 py-0.5 font-mono text-xs">{p}</span>
              ))}
            </div>
          </section>
        )}

        {hygiene.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold">Passive Header / Hygiene Observations</h3>
            <div className="flex flex-wrap gap-1.5">
              {hygiene.map((h) => (
                <span key={h} className="rounded-md bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-900 ring-1 ring-inset ring-amber-600/20">
                  {formatRiskFactor(h)}
                </span>
              ))}
            </div>
          </section>
        )}

        <div className="flex items-center justify-between border-t border-border pt-4">
          <Button
            size="md"
            loading={busy}
            onClick={() => onToggleIgnore(x)}
          >
            {x.test_status === "ignored" ? <><Eye className="h-4 w-4" /> Restore exposure</> : <><EyeOff className="h-4 w-4" /> Ignore exposure</>}
          </Button>
          {x.exploration_id && (
            <Link href={`/tasks/${x.exploration_id}`}>
              <Button size="md" variant="primary">Open Task #{x.exploration_id}</Button>
            </Link>
          )}
        </div>
      </div>
    </Dialog>
  );
}

export function ExposureTable({ targetId, threshold, version, onChanged }: {
  targetId: string;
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
  const [selected, setSelected] = useState<Exposure | null>(null);

  useEffect(() => {  // debounce free-text search
    const t = window.setTimeout(() => setFilters((f) => (f.q === query ? f : { ...f, q: query })), 300);
    return () => window.clearTimeout(t);
  }, [query]);
  useEffect(() => setOffset(0), [filters, targetId]);
  useEffect(() => {
    const controller = new AbortController();
    systemRequest<ExposurePage>(`asm/exposures?${exposureQuery(targetId, filters, PAGE_SIZE, offset)}`, { signal: controller.signal })
      .then((p) => { setPage(p); setError(null); })
      .catch((e) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load exposures."); });
    return () => controller.abort();
  }, [targetId, filters, offset, version]);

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
          options={[{ value: "", label: "Any status" }, ...TEST_STATUSES.map((s) => ({ value: s, label: capitalize(s) }))]} />
        <Select aria-label="Type" value={filters.assetType} onChange={(e) => set({ assetType: e.target.value })}
          options={[{ value: "", label: "Any type" }, ...ASSET_TYPES.map((t) => ({ value: t, label: ASSET_TYPE_LABELS[t] }))]} />
        <Select aria-label="Tech" value={filters.tech} onChange={(e) => set({ tech: e.target.value })}
          options={[{ value: "", label: "Any tech" }, ...(page?.tech ?? []).map((t) => ({ value: t, label: t }))]} />
        <Select aria-label="Task" value={filters.taskId} onChange={(e) => set({ taskId: e.target.value })}
          options={[
            { value: "", label: "All tasks" },
            ...(page?.tasks ?? []).map((t) => ({
              value: t.id,
              label: `#${t.id}${t.goal ? ` · ${t.goal.slice(0, 36)}${t.goal.length > 36 ? "…" : ""}` : ""}`,
            })),
          ]} />
        <label className="inline-flex items-center gap-1.5 text-sm text-muted-foreground">
          <input type="checkbox" checked={filters.hasSignal} onChange={(e) => set({ hasSignal: e.target.checked })} />
          Has scanner signal
        </label>
      </div>
      <ErrorText message={error} />
      {page && !page.exposures.length ? (
        <Empty title="No exposures match">Run a scan, or clear the filters.</Empty>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto">
          <table className="w-full text-sm">
            <thead className="sticky top-0 z-10 border-b border-border bg-card">
              <tr><Th>Score</Th><Th>Method</Th><Th>Path</Th><Th>Type</Th><Th>Auth</Th><Th>Tech</Th><Th>Signals</Th><Th>Status</Th><Th>Findings</Th><Th>Source</Th><Th>Task</Th><Th /></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {page?.exposures.map((x) => (
                <tr
                  key={x.id}
                  onClick={() => setSelected(x)}
                  className={cn("cursor-pointer hover:bg-muted/40", x.test_status === "ignored" && "opacity-55")}
                >
                  <Td><span title="Click to inspect score breakdown"><Score value={x.exposure_score} threshold={threshold} /></span></Td>
                  <Td className="font-mono text-xs">{x.method}</Td>
                  <Td className="max-w-[360px]">
                    <span className="block truncate font-mono text-xs" title={x.identifier}>{displayPath(x.identifier)}</span>
                    {x.params.length > 0 && <span className="text-[11px] text-muted-foreground">params: {x.params.join(", ")}</span>}
                  </Td>
                  <Td className="whitespace-nowrap text-xs">{ASSET_TYPE_LABELS[x.asset_type]}</Td>
                  <Td className="text-xs">{x.auth_required === null ? "—" : x.auth_required ? "Required" : <span className="font-medium text-red-700">None</span>}</Td>
                  <Td className="max-w-[140px] truncate text-xs text-muted-foreground">{x.tech_stack.join(", ") || "—"}</Td>
                  <Td><Signals x={x} onOpen={() => setSelected(x)} /></Td>
                  <Td><StatusPill value={x.test_status} /></Td>
                  <Td className="text-center tabular-nums">{x.findings_count || "—"}</Td>
                  <Td className="whitespace-nowrap text-xs text-muted-foreground">{x.source === "agent_runtime" ? "Agent" : "Pre-scan"}</Td>
                  <Td className="whitespace-nowrap text-xs">
                    {!x.exploration_id && <span className="text-muted-foreground">Manual</span>}
                    {x.task_ids.map((id, i) => (
                      <span key={id}>
                        {(i > 0 || !x.exploration_id) && <span className="text-muted-foreground"> · </span>}
                        <Link onClick={(e) => e.stopPropagation()} className="text-brand hover:underline" href={`/tasks/${id}`} title={id === x.exploration_id ? x.campaign_goal ?? "" : ""}>#{id}</Link>
                      </span>
                    ))}
                  </Td>
                  <Td>
                    <Button size="icon" aria-label={x.test_status === "ignored" ? "Restore exposure" : "Ignore exposure"}
                      title={x.test_status === "ignored" ? "Restore (planner may test it again)" : "Ignore (planner skips it)"}
                      loading={busy === x.id} onClick={(e) => { e.stopPropagation(); void toggleIgnore(x); }}>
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
      <ExposureDetailDialog
        x={selected}
        threshold={threshold}
        busy={busy === selected?.id}
        onClose={() => setSelected(null)}
        onToggleIgnore={(x) => { void toggleIgnore(x); setSelected(null); }}
      />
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
