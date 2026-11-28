"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Bug, Crosshair, GitCompareArrows, Pencil, Play, Plus, Radar, ShieldAlert, Trash2 } from "lucide-react";
import { Button, Card, Confirm, Dialog, Empty, ErrorText, Field, Input, Metric, Notice, Select, StatusPill, Textarea } from "@/components/ui";
import { systemRequest } from "@/lib/system-client";
import { SCAN_INTERVALS, formatScopeRules, parseScopeRules, type Profile, type Snapshot, type Summary, type Target } from "@/lib/asm";
import { cn } from "@/lib/utils";
import { ExposureTable, SnapshotDiff } from "./asm-panels";

const POLL_MS = 3000;
const POLL_LIMIT = 140; // ~7 minutes (full profile + vuln step); a longer scan keeps running and shows up on refresh

type TargetForm = { id?: string; name: string; base_url: string; profile: string; scope: string };

export function AsmPage() {
  const [targets, setTargets] = useState<Target[] | null>(null);
  const [targetId, setTargetId] = useState("");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [tab, setTab] = useState<"exposures" | "diff">("exposures");
  const [version, setVersion] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<TargetForm | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [pending, setPending] = useState(false);
  const [scanning, setScanning] = useState(false);
  const target = targets?.find((t) => t.id === targetId);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    systemRequest<Profile[]>("asm/profiles").then(setProfiles).catch(() => setProfiles([]));
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    systemRequest<Target[]>("asm/targets", { signal: controller.signal })
      .then((list) => {
        setTargets(list);
        setTargetId((id) => (list.some((t) => t.id === id) ? id : list[0]?.id ?? ""));
      })
      .catch((e) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load targets."); });
    return () => controller.abort();
  }, [version]);
  useEffect(() => {
    if (!targetId) return;
    const controller = new AbortController();
    Promise.all([
      systemRequest<Summary>(`asm/targets/${targetId}/summary`, { signal: controller.signal }),
      systemRequest<Snapshot[]>(`asm/targets/${targetId}/snapshots`, { signal: controller.signal }),
    ])
      .then(([s, snaps]) => { setSummary(s); setSnapshots(snaps); setError(null); })
      .catch((e) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load the surface."); });
    return () => controller.abort();
  }, [targetId, version]);

  async function startScan() {
    if (!target) return;
    setScanning(true);
    setError(null);
    const before = snapshots[0]?.id;
    try {
      await systemRequest(`asm/targets/${target.id}/scans`, { method: "POST", body: JSON.stringify({}) });
      for (let i = 0; i < POLL_LIMIT; i++) {
        await new Promise((r) => window.setTimeout(r, POLL_MS));
        const [latest] = await systemRequest<Snapshot[]>(`asm/targets/${target.id}/snapshots?limit=1`);
        if (latest && latest.id !== before && latest.status !== "running") break;
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start the scan.");
    } finally {
      setScanning(false);
      refresh();
    }
  }

  async function setSchedule(minutes: number) {
    if (!target) return;
    setError(null);
    try {
      await systemRequest(`asm/targets/${target.id}`, { method: "PUT", body: JSON.stringify({ scan_interval_minutes: minutes }) });
      refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not change the schedule.");
    }
  }

  async function saveTarget(event: FormEvent) {
    event.preventDefault();
    if (!form) return;
    const { rules, errors } = parseScopeRules(form.scope);
    if (errors.length) return setError(errors.join(" "));
    setPending(true);
    setError(null);
    try {
      const saved = form.id
        ? await systemRequest<Target>(`asm/targets/${form.id}`, { method: "PUT", body: JSON.stringify({ name: form.name, profile: form.profile, scope_rules: rules }) })
        : await systemRequest<Target>("asm/targets", { method: "POST", body: JSON.stringify({ name: form.name, base_url: form.base_url, profile: form.profile, ...(rules.length ? { scope_rules: rules } : {}) }) });
      setForm(null);
      setTargetId(saved.id);
      refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the target.");
    } finally {
      setPending(false);
    }
  }

  async function deleteTarget() {
    if (!target) return;
    setPending(true);
    try {
      await systemRequest(`asm/targets/${target.id}`, { method: "DELETE" });
      setDeleting(false);
      setTargetId("");
      refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not delete the target.");
      setDeleting(false);
    } finally {
      setPending(false);
    }
  }

  const threshold = summary?.high_risk_threshold ?? 70;
  const revoked = !!target && target.scope_rules.length === 0;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="space-y-3 border-b border-border bg-card px-6 pb-3 pt-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Attack Surface</h1>
            <p className="text-sm text-muted-foreground">Scored web surface of each target: what tasks attack first, and what changed between scans.</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {targets && targets.length > 0 && (
              <Select aria-label="Target" className="max-w-[280px]" value={targetId} onChange={(e) => setTargetId(e.target.value)}
                options={targets.map((t) => ({ value: t.id, label: `${t.name} — ${t.base_url}` }))} />
            )}
            {target && (
              <>
                <Button size="md" variant="primary" loading={scanning} disabled={revoked} onClick={() => void startScan()}
                  title={revoked ? "Scope is revoked; edit the target to scan" : `Scan with ${target.profile}`}>
                  <Play className="h-4 w-4" /> {scanning ? "Scanning…" : "Scan now"}
                </Button>
                <Select aria-label="Scan schedule" value={String(target.scan_interval_minutes ?? 0)}
                  onChange={(e) => void setSchedule(Number(e.target.value))}
                  options={[...SCAN_INTERVALS.map((o) => ({ value: String(o.value), label: o.label })),
                    ...(SCAN_INTERVALS.some((o) => o.value === (target.scan_interval_minutes ?? 0)) ? []
                      : [{ value: String(target.scan_interval_minutes), label: `Every ${target.scan_interval_minutes} min` }])]} />
                <Button size="md" aria-label="Edit target" onClick={() => setForm({ id: target.id, name: target.name, base_url: target.base_url, profile: target.profile, scope: formatScopeRules(target.scope_rules) })}>
                  <Pencil className="h-4 w-4" />
                </Button>
                <Button size="md" aria-label="Delete target" onClick={() => setDeleting(true)}><Trash2 className="h-4 w-4" /></Button>
              </>
            )}
            <Button size="md" onClick={() => setForm({ name: "", base_url: "", profile: "quick-web-surface", scope: "" })}>
              <Plus className="h-4 w-4" /> New target
            </Button>
          </div>
        </div>
        {target && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
            <span>Scope: {revoked ? <span className="font-medium text-red-700">revoked — all requests refused</span> : target.scope_rules.map((r) => `${r.kind} ${r.value}`).join(", ")}</span>
            <span>Profile: {target.profile}</span>
            {snapshots[0] && <span className="inline-flex items-center gap-1.5">Last scan: <StatusPill value={snapshots[0].status} /></span>}
            {target.next_scan_at && <span>Next scan: {new Date(target.next_scan_at).toLocaleString()}</span>}
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-auto p-6">
        <ErrorText message={error} />
        {targets && !targets.length && (
          <Card><Empty title="No targets yet">A task creates its target from the URL in its description, or add one with New target.</Empty></Card>
        )}
        {target && summary && (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Metric label="Exposed endpoints" value={summary.exposed_endpoints} icon={<Radar className="h-4 w-4" />} hint="Distinct, not ignored" />
              <Metric label="High-risk surfaces" value={<span className={cn(summary.high_risk > 0 && "text-red-700")}>{summary.high_risk}</span>} icon={<ShieldAlert className="h-4 w-4" />} hint={`Score ≥ ${threshold}`} />
              <Metric label="Exploited / findings linked" value={`${summary.exploited} / ${summary.findings_linked}`} icon={<Bug className="h-4 w-4" />} hint="Exposures with a finding" />
              <Metric label="New drifts" value={summary.new_drifts} icon={<GitCompareArrows className="h-4 w-4" />} hint="Added in the latest scan" />
            </div>
            <Card className="flex min-h-[420px] flex-col overflow-hidden">
              <div className="flex gap-1 border-b border-border px-3 pt-2" role="tablist">
                {([["exposures", "Exposures", Crosshair], ["diff", "Snapshot diff", GitCompareArrows]] as const).map(([key, label, Icon]) => (
                  <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                    className={cn("inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium transition-colors",
                      tab === key ? "border-brand text-foreground" : "border-transparent text-muted-foreground hover:text-foreground")}>
                    <Icon className="h-4 w-4" /> {label}
                  </button>
                ))}
              </div>
              {tab === "exposures"
                ? <ExposureTable targetId={target.id} threshold={threshold} version={version} onChanged={refresh} />
                : <SnapshotDiff targetId={target.id} snapshots={snapshots} />}
            </Card>
          </>
        )}
      </div>

      <Dialog open={!!form} onOpenChange={(v) => !pending && !v && setForm(null)} size="md"
        title={form?.id ? "Edit target" : "New target"}
        description="Only add web applications you are authorized to test. Every request is refused outside the scope rules.">
        {form && (
          <form onSubmit={saveTarget} className="space-y-4">
            <Field label="Name"><Input required maxLength={200} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            <Field label="Base URL" help={form.id ? "The origin cannot change; create another target instead." : "Origin of the web app, e.g. http://juice:3000"}>
              <Input required disabled={!!form.id} value={form.base_url} placeholder="http://juice:3000" onChange={(e) => setForm({ ...form, base_url: e.target.value })} />
            </Field>
            <Field label="Scan profile">
              <Select value={form.profile} onChange={(e) => setForm({ ...form, profile: e.target.value })}
                options={profiles.map((p) => ({ value: p.key, label: p.name }))} />
            </Field>
            <Field label="Scope rules" help={form.id ? "One rule per line: kind value. Empty revokes the scope: every task on this target stops sending requests." : "One rule per line: kind value (url, host_port, root_domain, subdomain, ip, cidr). Empty = the base URL's origin only."}>
              <Textarea rows={4} className="font-mono text-xs" value={form.scope} placeholder="url http://juice:3000" onChange={(e) => setForm({ ...form, scope: e.target.value })} />
            </Field>
            {form.id && !form.scope.trim() && <Notice>Saving with no rules revokes this target&apos;s scope.</Notice>}
            <div className="flex justify-end gap-2 border-t border-border pt-4">
              <Button disabled={pending} onClick={() => setForm(null)}>Cancel</Button>
              <Button type="submit" variant="primary" loading={pending}>{form.id ? "Save" : "Create target"}</Button>
            </div>
          </form>
        )}
      </Dialog>
      <Confirm open={deleting} onOpenChange={setDeleting} pending={pending} onConfirm={() => void deleteTarget()}
        title="Delete target?" confirmLabel="Delete"
        description="Deletes its snapshots, exposures and drifts. A target used by tasks cannot be deleted; revoke its scope instead." />
    </div>
  );
}
