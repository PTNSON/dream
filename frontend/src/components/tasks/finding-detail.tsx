"use client";

import { useState, type ReactNode } from "react";
import { ChevronRight, FileText, Globe, Pencil, ShieldAlert, Terminal } from "lucide-react";
import { toast } from "sonner";
import { Button, ErrorText, MarkdownView, SeverityBadge, Select, StatusPill } from "@/components/ui";
import { taskRequest, useTaskResource } from "@/lib/task-client";
import { dateTime, taskNodeSeverity, type Node } from "@/lib/task-types";
import { displayAuthority, pathOf, requestHead, responseHead, type Message } from "@/lib/traffic";
import { METRICS, SEVERITY_COLOR, evaluate, normalizeVector, type MetricKey, type Vector } from "@/lib/cvss";
import { cn } from "@/lib/utils";
import { MethodTag, StatusTag } from "../traffic/shared";

type Binding = {
  id: string;
  position: number;
  source_kind: "traffic" | "activity" | string;
  source_id: string;
  role: string;
  note: string;
  summary?: { method?: string; url?: string; status?: number | null; command?: string };
};
type EvidencePage = { bindings: Binding[]; has_more: boolean; next_after_position: number | null; report_status?: string };
type TrafficSnapshot = { method: string; url: string; status: number | null; request?: Message; response?: Message };
type ActivitySnapshot = { worker?: string; kind?: string; summary?: string; detail?: string };

const ROLE: Record<string, { label: string; tone: string }> = {
  proof: { label: "Proof", tone: "bg-red-50 text-red-700 ring-red-200" },
  baseline: { label: "Baseline", tone: "bg-slate-100 text-slate-600 ring-slate-200" },
  verification: { label: "Verification", tone: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
  supporting: { label: "Supporting", tone: "bg-blue-50 text-blue-700 ring-blue-200" },
};
// Payload fields already shown elsewhere in this panel.
const SHOWN = new Set(["title", "summary", "detail", "description", "severity", "poc", "report", "proof", "asset_ids", "cvss_vector", "cvss_score"]);
const humanize = (key: string) => key.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

function Section({ title, children, extra }: { title: string; children: ReactNode; extra?: ReactNode }) {
  return (
    <section className="space-y-2">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{title}</h3>
        {extra}
      </div>
      {children}
    </section>
  );
}
function Code({ children, dark = false }: { children: ReactNode; dark?: boolean }) {
  return (
    <pre
      className={cn(
        "max-h-[40vh] overflow-auto whitespace-pre-wrap break-words rounded-lg px-4 py-3 font-mono text-[12px] leading-relaxed",
        dark ? "bg-slate-900 text-slate-100" : "border border-border bg-slate-50",
      )}
    >
      {children}
    </pre>
  );
}

/** Readable view of one finding: description, proof of concept, then its saved evidence. */
export function FindingDetail({ id, node }: { id: string; node: Node }) {
  const detail = useTaskResource<Node>(`/${id}/nodes/${node.id}`, 0);
  const payload = (detail.data?.payload ?? node.payload ?? {}) as Record<string, unknown>;
  const [position, setPosition] = useState(-1);
  const evidence = useTaskResource<EvidencePage>(`/${id}/findings/${node.id}/evidence?limit=25&after_position=${position}`, 0);
  const [open, setOpen] = useState<string | null>(null);

  const description = String(payload.detail ?? payload.description ?? "");
  const poc = typeof payload.poc === "string" ? payload.poc : "";
  const report = typeof payload.report === "string" ? payload.report : "";
  const extra = Object.entries(payload).filter(([k, v]) => !SHOWN.has(k) && v !== null && v !== "" && typeof v !== "object");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <SeverityBadge severity={taskNodeSeverity(node)} />
        <StatusPill value={node.state} />
        <span className="font-mono text-xs text-muted-foreground">#{node.id}</span>
        <span className="text-xs text-muted-foreground">· reported {dateTime(node.created_at)}</span>
        {evidence.data?.report_status && <span className="text-xs text-muted-foreground">· report {evidence.data.report_status}</span>}
      </div>
      <ErrorText message={detail.error} />

      <CvssPanel
        id={id}
        findingId={node.id}
        vector={typeof payload.cvss_vector === "string" ? payload.cvss_vector : ""}
        score={typeof payload.cvss_score === "number" ? payload.cvss_score : null}
        onSaved={detail.reload}
      />

      <Section title="Description">
        {description ? <MarkdownView value={description} /> : <p className="text-sm text-muted-foreground">No description recorded.</p>}
      </Section>

      {poc && (
        <Section title="Proof of concept">
          <Code dark>{poc}</Code>
        </Section>
      )}

      {extra.length > 0 && (
        <Section title="Details">
          <dl className="divide-y divide-border rounded-lg border border-border">
            {extra.map(([k, v]) => (
              <div key={k} className="grid grid-cols-[140px_1fr] gap-3 px-3 py-2 text-sm">
                <dt className="text-xs text-muted-foreground">{humanize(k)}</dt>
                <dd className="min-w-0 break-words">{String(v)}</dd>
              </div>
            ))}
          </dl>
        </Section>
      )}

      <Section title={`Evidence${evidence.data ? ` · ${evidence.data.bindings.length}${evidence.data.has_more ? "+" : ""}` : ""}`}>
        <ErrorText message={evidence.error} />
        {evidence.data?.bindings.length ? (
          <ul className="space-y-2">
            {evidence.data.bindings.map((b) => (
              <EvidenceCard key={b.id} id={id} findingId={node.id} binding={b} open={open === b.id} onToggle={() => setOpen(open === b.id ? null : b.id)} />
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">{evidence.loading || !evidence.data ? "Loading evidence…" : "No evidence has been attached to this finding."}</p>
        )}
        {evidence.data?.has_more && (
          <Button size="xs" onClick={() => setPosition(evidence.data!.next_after_position!)}>
            More evidence
          </Button>
        )}
      </Section>

      {report && (
        <Section title="Written report">
          <details className="rounded-lg border border-border px-4 py-2">
            <summary className="flex cursor-pointer items-center gap-2 text-sm text-muted-foreground">
              <FileText className="h-3.5 w-3.5" /> Show the report written for this finding
            </summary>
            <div className="pt-3">
              <MarkdownView value={report} />
            </div>
          </details>
        </Section>
      )}
    </div>
  );
}

function EvidenceCard({ id, findingId, binding, open, onToggle }: { id: string; findingId: string; binding: Binding; open: boolean; onToggle: () => void }) {
  const role = ROLE[binding.role] ?? ROLE.supporting;
  const http = binding.source_kind === "traffic";
  const s = binding.summary ?? {};
  return (
    <li className={cn("overflow-hidden rounded-lg border", open ? "border-brand/40" : "border-border")}>
      <button onClick={onToggle} className="flex w-full items-center gap-2.5 px-3 py-2.5 text-left hover:bg-muted/40">
        <ChevronRight className={cn("h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
        <span className={cn("shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ring-1 ring-inset", role.tone)}>{role.label}</span>
        {http ? (
          <>
            <Globe className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            {s.method && <MethodTag method={s.method} />}
            <span className="min-w-0 flex-1 truncate font-mono text-[12.5px]" title={s.url}>
              {s.url ? pathOf(s.url) : `Exchange #${binding.source_id}`}
            </span>
            <StatusTag status={s.status ?? null} />
          </>
        ) : (
          <>
            <Terminal className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            <span className="min-w-0 flex-1 truncate font-mono text-[12.5px]" title={s.command}>
              {s.command || `Recorded step #${binding.source_id}`}
            </span>
          </>
        )}
      </button>
      {binding.note && <p className="border-t border-border/60 px-3 py-1.5 text-xs text-muted-foreground">{binding.note}</p>}
      {open && <EvidenceBody id={id} findingId={findingId} binding={binding} />}
    </li>
  );
}

/** Loads the saved snapshot and shows it as HTTP messages or a command with its output. */
function EvidenceBody({ id, findingId, binding }: { id: string; findingId: string; binding: Binding }) {
  const res = useTaskResource<{ bindings: (Binding & { content: TrafficSnapshot & ActivitySnapshot })[] }>(`/${id}/findings/${findingId}/evidence/${binding.id}`, 0);
  const content = res.data?.bindings[0]?.content;
  if (res.error) return <div className="border-t border-border p-3"><ErrorText message={res.error} /></div>;
  if (!content) return <p className="border-t border-border px-4 py-3 text-xs text-muted-foreground">Loading saved evidence…</p>;

  if (binding.source_kind === "traffic") {
    const req = content.request ?? {};
    const resp = content.response ?? {};
    return (
      <div className="space-y-3 border-t border-border px-4 py-3">
        <p className="break-all font-mono text-xs text-muted-foreground">
          {displayAuthority(safeHost(content.url), null)} · saved copy of exchange #{binding.source_id}
        </p>
        <div className="space-y-1.5">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Request</p>
          <Code dark>{requestHead(content, req)}</Code>
          {req.body && <Code>{req.body}</Code>}
        </div>
        <div className="space-y-1.5">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Response</p>
          <Code dark>{responseHead(content, resp)}</Code>
          {resp.body ? <Code>{resp.body}</Code> : <p className="text-xs text-muted-foreground">(empty body)</p>}
        </div>
      </div>
    );
  }
  return (
    <div className="space-y-3 border-t border-border px-4 py-3">
      {content.summary && (
        <div className="space-y-1.5">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{content.kind === "tool_use" ? "Command" : "Step"}</p>
          <Code dark>{content.summary}</Code>
        </div>
      )}
      {content.detail && (
        <div className="space-y-1.5">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Output</p>
          <Code>{content.detail}</Code>
        </div>
      )}
      {content.worker && <p className="text-xs text-muted-foreground">Recorded by {content.worker}</p>}
    </div>
  );
}

function safeHost(url: string) {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

const DEFAULT_VECTOR: Vector = { AV: "N", AC: "L", PR: "N", UI: "N", S: "U", C: "H", I: "H", A: "H" };

/** CVSS 3.1 score for the finding, with an operator override editor. */
function CvssPanel({ id, findingId, vector, score, onSaved }: { id: string; findingId: string; vector: string; score: number | null; onSaved: () => void }) {
  const current = evaluate(vector);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Vector>(current?.metrics ?? DEFAULT_VECTOR);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const preview = evaluate(normalizeVector(draft))!;

  async function save(clear = false) {
    setBusy(true);
    setError(null);
    try {
      await taskRequest(`/${id}/findings/${findingId}/cvss`, { method: "PUT", body: JSON.stringify({ cvss_vector: clear ? "" : normalizeVector(draft) }) });
      toast.success(clear ? "CVSS cleared" : `CVSS updated — ${preview.score} ${preview.severity}`);
      setEditing(false);
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the CVSS vector.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section
      title="CVSS 3.1"
      extra={
        !editing && (
          <button
            className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            onClick={() => {
              setDraft(current?.metrics ?? DEFAULT_VECTOR);
              setError(null);
              setEditing(true);
            }}
          >
            <Pencil className="h-3 w-3" /> {current ? "Adjust" : "Set score"}
          </button>
        )
      }
    >
      {!editing ? (
        current ? (
          <div className="space-y-3 rounded-lg border border-border p-4">
            <div className="flex items-center gap-4">
              <div className={cn("flex h-14 w-14 shrink-0 flex-col items-center justify-center rounded-lg text-white", SEVERITY_COLOR[current.severity].split(" ")[1])}>
                <span className="text-xl font-bold leading-none">{current.score.toFixed(1)}</span>
              </div>
              <div className="min-w-0">
                <p className={cn("text-sm font-semibold uppercase", SEVERITY_COLOR[current.severity].split(" ")[0])}>{current.severity}</p>
                <code className="break-all text-xs text-muted-foreground">{current.vector}</code>
              </div>
            </div>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 sm:grid-cols-4">
              {METRICS.map((m) => (
                <div key={m.key} className="min-w-0">
                  <dt className="truncate text-[10px] uppercase tracking-wide text-muted-foreground" title={m.name}>
                    {m.name}
                  </dt>
                  <dd className="truncate text-xs font-medium">{(m.values as Record<string, string>)[current.metrics[m.key as MetricKey]]}</dd>
                </div>
              ))}
            </dl>
          </div>
        ) : (
          <div className="flex items-center gap-2 rounded-lg border border-dashed border-border px-4 py-3 text-sm text-muted-foreground">
            <ShieldAlert className="h-4 w-4" /> No CVSS score — severity shown is the agent's label{score !== null ? ` (${score})` : ""}.
          </div>
        )
      ) : (
        <div className="space-y-3 rounded-lg border border-brand/40 bg-brand-subtle/30 p-4">
          <div className="flex items-center gap-3">
            <div className={cn("flex h-12 w-12 shrink-0 flex-col items-center justify-center rounded-lg text-white", SEVERITY_COLOR[preview.severity].split(" ")[1])}>
              <span className="text-lg font-bold leading-none">{preview.score.toFixed(1)}</span>
            </div>
            <div>
              <p className={cn("text-sm font-semibold uppercase", SEVERITY_COLOR[preview.severity].split(" ")[0])}>{preview.severity}</p>
              <code className="break-all text-[11px] text-muted-foreground">{preview.vector}</code>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {METRICS.map((m) => (
              <label key={m.key} className="block text-xs">
                <span className="mb-0.5 block truncate text-muted-foreground" title={m.name}>
                  {m.name}
                </span>
                <Select
                  aria-label={m.name}
                  className="h-8 w-full text-xs"
                  value={draft[m.key as MetricKey]}
                  onChange={(e) => setDraft((d) => ({ ...d, [m.key]: e.target.value }))}
                  options={Object.entries(m.values).map(([v, label]) => ({ value: v, label: `${label} (${v})` }))}
                />
              </label>
            ))}
          </div>
          <ErrorText message={error} />
          <div className="flex flex-wrap items-center justify-between gap-2">
            {current ? (
              <Button size="xs" variant="ghost" disabled={busy} onClick={() => void save(true)}>
                Clear score
              </Button>
            ) : (
              <span />
            )}
            <div className="flex gap-2">
              <Button size="sm" disabled={busy} onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" loading={busy} onClick={() => void save()}>
                Save
              </Button>
            </div>
          </div>
        </div>
      )}
    </Section>
  );
}
