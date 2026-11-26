"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button, Checkbox, Dialog, ErrorText, Field, Input, Select, Textarea } from "@/components/ui";
import { METHODS, exactAuthority, formatBytes, headerText, parseHeaderLines, type FlowDetail, type Host, type ResendResult } from "@/lib/traffic";
import { MethodTag, StatusTag, readJson } from "./shared";

/** Edit a saved request and send it through Dream's own scope-checked path. */
export function ResendDialog({ taskId, flow, onClose, onSent }: { taskId: string; flow: FlowDetail; onClose: () => void; onSent: () => void }) {
  const [draft, setDraft] = useState({ method: flow.method || "GET", url: flow.url, headers: headerText(flow.request), body: flow.request.body ?? "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ResendResult | null>(null);

  async function send() {
    setBusy(true);
    setError(null);
    try {
      const headers = parseHeaderLines(draft.headers);
      const r = await readJson<ResendResult>(`/api/tasks/${taskId}/traffic/resend`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ method: draft.method, url: draft.url, headers, body: draft.body }),
      });
      setResult(r);
      onSent();
      toast.success(`Resent ${draft.method} — status ${r.status}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open
      size="lg"
      onOpenChange={(v) => !v && !busy && onClose()}
      title="Resend request"
      description="Sent through Dream's request path: scope-checked and recorded as new traffic."
    >
      {result ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <MethodTag method={draft.method} />
            <StatusTag status={result.status} />
            <span className="text-muted-foreground">{result.body_length.toLocaleString()} response bytes</span>
            {result.evidence_id != null && <span className="text-muted-foreground">Saved as exchange #{result.evidence_id}</span>}
          </div>
          <p className="break-all font-mono text-xs">{result.url}</p>
          <pre className="overflow-x-auto rounded-lg bg-slate-900 px-4 py-3 font-mono text-[12px] text-slate-100">
            {Object.entries(result.headers).map(([n, v]) => `${n}: ${v}`).join("\n")}
          </pre>
          <pre className="max-h-[40vh] overflow-auto whitespace-pre-wrap break-all rounded-lg border border-border bg-slate-50 px-4 py-3 font-mono text-[12px]">{result.body}</pre>
          {result.body_length > result.body.length && (
            <p className="text-[11px] text-muted-foreground">
              Showing the first {result.body.length.toLocaleString()} characters; all {result.body_length.toLocaleString()} bytes are saved with exchange #{result.evidence_id ?? "—"}.
            </p>
          )}
          <div className="flex justify-end gap-2 border-t border-border pt-4">
            <Button onClick={() => setResult(null)}>Edit and resend again</Button>
            <Button variant="primary" onClick={onClose}>
              Done
            </Button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <ErrorText message={error} />
          <div className="flex gap-2">
            <Select aria-label="Method" value={draft.method} onChange={(e) => setDraft((d) => ({ ...d, method: e.target.value }))} options={METHODS.map((m) => ({ value: m, label: m }))} />
            <Input aria-label="URL" className="flex-1 font-mono text-xs" maxLength={8000} spellCheck={false} value={draft.url} placeholder="https://…" onChange={(e) => setDraft((d) => ({ ...d, url: e.target.value }))} />
          </div>
          <Field label="Headers" help='One "Name: value" per line; lines starting with // are ignored.'>
            <Textarea rows={7} className="font-mono text-xs" spellCheck={false} value={draft.headers} onChange={(e) => setDraft((d) => ({ ...d, headers: e.target.value }))} />
          </Field>
          <Field label="Body">
            <Textarea rows={8} className="font-mono text-xs" spellCheck={false} value={draft.body} onChange={(e) => setDraft((d) => ({ ...d, body: e.target.value }))} />
          </Field>
          <div className="flex justify-end gap-2 border-t border-border pt-4">
            <Button disabled={busy} onClick={onClose}>
              Cancel
            </Button>
            <Button variant="primary" loading={busy} disabled={!draft.url.trim()} onClick={() => void send()}>
              Send request
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}

/** Captured hosts in the current scope; remove every exchange for chosen host:port entries. */
export function HostsDialog({ hosts, scope, onClose, onRemove }: { hosts: Host[]; scope: string; onClose: () => void; onRemove: (keys: string[]) => void }) {
  const keys = hosts.flatMap((h) => (h.host ? [exactAuthority(h.host, h.port)] : []));
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const all = keys.length > 0 && keys.every((k) => selected.has(k));
  const max = Math.max(1, ...hosts.map((h) => h.flows));
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()} title="Captured hosts" description={`Hosts recorded in ${scope}. Bytes pinned to findings stay available after removal.`}>
      <div className="space-y-3">
        {hosts.length ? (
          <>
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <Checkbox checked={all} onChange={(v) => setSelected(v ? new Set(keys) : new Set())} label={`Select all ${hosts.length}`} />
              <span>
                {hosts.reduce((n, h) => n + h.flows, 0).toLocaleString()} exchanges · {formatBytes(hosts.reduce((n, h) => n + h.response_bytes, 0))}
              </span>
            </div>
            <ul className="max-h-[50vh] divide-y divide-border overflow-y-auto rounded-lg border border-border">
              {hosts.map((h) => {
                if (!h.host) return null;
                const key = exactAuthority(h.host, h.port);
                return (
                  <li key={key} className="flex items-center gap-3 px-3 py-2">
                    <Checkbox
                      checked={selected.has(key)}
                      onChange={(v) =>
                        setSelected((s) => {
                          const next = new Set(s);
                          if (v) next.add(key);
                          else next.delete(key);
                          return next;
                        })
                      }
                      label={<span className="font-mono text-xs">{key}</span>}
                    />
                    <span className="ml-auto h-1.5 w-24 overflow-hidden rounded-full bg-slate-100">
                      <span className="block h-full rounded-full bg-brand/60" style={{ width: `${(h.flows / max) * 100}%` }} />
                    </span>
                    <span className="w-28 text-right font-mono text-[11px] text-muted-foreground">
                      {h.flows.toLocaleString()} · {formatBytes(h.response_bytes)}
                    </span>
                  </li>
                );
              })}
            </ul>
            <div className="flex justify-end">
              <Button variant="danger" disabled={!selected.size} onClick={() => onRemove([...selected])}>
                Remove selected ({selected.size})
              </Button>
            </div>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">No captured hosts in this scope.</p>
        )}
      </div>
    </Dialog>
  );
}

type FindingNode = { id: string; payload?: { title?: string; severity?: string } | null; label?: string };

/** Attach selected exchanges to a finding of the task as saved evidence. */
export function LinkDialog({ taskId, ids, onClose, onLinked }: { taskId: string; ids: string[]; onClose: () => void; onLinked: () => void }) {
  const [findings, setFindings] = useState<FindingNode[] | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    readJson<{ nodes: FindingNode[] }>(`/api/tasks/${taskId}/nodes?kind=finding&limit=100`)
      .then((r) => setFindings(r.nodes ?? []))
      .catch((e) => setError(e.message));
  }, [taskId]);
  async function link() {
    if (!chosen) return;
    setBusy(true);
    setError(null);
    try {
      await readJson(`/api/tasks/${taskId}/findings/${chosen}/evidence`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ traffic_refs: ids.map((id) => ({ traffic_id: Number(id) })) }),
      });
      toast.success(`Linked ${ids.length} exchange${ids.length === 1 ? "" : "s"} to finding #${chosen}`);
      onLinked();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog open onOpenChange={(v) => !v && !busy && onClose()} title="Link to finding" description={`Attach ${ids.length} selected exchange${ids.length === 1 ? "" : "s"} to a finding of task #${taskId} as saved proof.`}>
      <div className="space-y-3">
        <ErrorText message={error} />
        {!findings ? (
          !error && <p className="text-sm text-muted-foreground">Loading findings…</p>
        ) : findings.length ? (
          <ul className="max-h-[50vh] space-y-1 overflow-y-auto">
            {findings.map((f) => (
              <li key={f.id}>
                <button
                  type="button"
                  onClick={() => setChosen(f.id)}
                  className={`flex w-full items-center gap-2 rounded-md border px-3 py-2 text-left text-sm ${chosen === f.id ? "border-brand bg-brand-subtle/50" : "border-border hover:bg-muted/50"}`}
                >
                  <code className="text-xs text-muted-foreground">#{f.id}</code>
                  <span className="truncate">{f.payload?.title?.trim() || f.label || "Untitled finding"}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">This task has no findings yet.</p>
        )}
        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <Button disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={busy} disabled={!chosen} onClick={() => void link()}>
            Link evidence
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
