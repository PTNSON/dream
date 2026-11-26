"use client";

import { useState, type ReactNode } from "react";
import { ChevronRight, FileText, Globe, Terminal } from "lucide-react";
import { Button, ErrorText, MarkdownView, SeverityBadge, StatusPill } from "@/components/ui";
import { useTaskResource } from "@/lib/task-client";
import { dateTime, taskNodeSeverity, type Node } from "@/lib/task-types";
import { displayAuthority, pathOf, requestHead, responseHead, type Message } from "@/lib/traffic";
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
const SHOWN = new Set(["title", "summary", "detail", "description", "severity", "poc", "report", "proof", "asset_ids"]);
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
