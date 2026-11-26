"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Pencil, Plus, Trash2, Zap } from "lucide-react";
import { toast } from "sonner";
import { Button, Checkbox, Confirm, Empty, ErrorText, Field, Input, Notice, Select, Switch, Textarea } from "@/components/ui";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { Trigger } from "@/lib/system-types";
import { Chip } from "../shared";

const payload = (t: Trigger) => ({ event: t.event, message: t.message, enabled: t.enabled, filters: t.filters, interval_seconds: t.interval_seconds });

/** Events that make this agent run on its own. */
export function AgentTriggers({ agentKey, role, busy, setBusy }: { agentKey: string; role: string; busy: boolean; setBusy: (v: boolean) => void }) {
  const [triggers, setTriggers] = useState<Trigger[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<Trigger | "new" | null>(null);
  const [deleting, setDeleting] = useState<Trigger | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setTriggers(await systemRequest<Trigger[]>(`agents/${agentKey}/triggers`));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [agentKey]);
  useEffect(() => {
    void load();
  }, [load]);

  async function toggle(t: Trigger, enabled: boolean) {
    setBusy(true);
    try {
      await putSystem(`agents/${agentKey}/triggers/${t.id}`, { ...payload(t), enabled });
      toast.success(`Trigger ${enabled ? "enabled" : "disabled"}`);
      await load();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await systemRequest(`agents/${agentKey}/triggers/${deleting.id}`, { method: "DELETE" });
      setDeleting(null);
      toast.success("Trigger deleted");
      await load();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">Run this agent automatically when an event happens.</p>
        <Button variant="primary" onClick={() => setEditing("new")} disabled={busy || Boolean(editing)}>
          <Plus className="h-3.5 w-3.5" /> Add trigger
        </Button>
      </div>
      <ErrorText message={error} />
      {editing && (
        <TriggerForm
          key={editing === "new" ? "new" : String(editing.id)}
          agentKey={agentKey}
          role={role}
          value={editing === "new" ? null : editing}
          busy={busy}
          setBusy={setBusy}
          onCancel={() => setEditing(null)}
          onSaved={async () => {
            setEditing(null);
            await load();
          }}
        />
      )}
      {loading ? (
        <p className="text-sm text-muted-foreground">Loading triggers…</p>
      ) : !triggers.length && !editing ? (
        <Empty title="No triggers yet">Create a trigger to invoke this agent when a supported event occurs.</Empty>
      ) : (
        <ul className="space-y-2">
          {triggers.map((t) => (
            <li key={t.id} className="flex items-start gap-3 rounded-xl border border-border bg-card p-4">
              <span className="mt-0.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
                <Zap className="h-4 w-4" />
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <code className="text-sm font-medium">{t.event}</code>
                  {t.interval_seconds && <Chip>every {t.interval_seconds}s</Chip>}
                  {Object.keys(t.filters).length > 0 && <Chip tone="brand">{Object.keys(t.filters).join(", ")}</Chip>}
                </div>
                <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">{t.message}</p>
              </div>
              <div className="flex items-center gap-1">
                <Switch size="sm" checked={t.enabled} disabled={busy} label={`Enable ${t.event} trigger`} onChange={(v) => void toggle(t, v)} />
                <Button size="icon" variant="ghost" aria-label={`Edit trigger ${t.id}`} disabled={busy} onClick={() => setEditing(t)}>
                  <Pencil className="h-3.5 w-3.5" />
                </Button>
                <Button size="icon" variant="ghost" aria-label={`Delete trigger ${t.id}`} disabled={busy} onClick={() => setDeleting(t)}>
                  <Trash2 className="h-3.5 w-3.5 text-danger" />
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <Notice>New or edited triggers apply to future events. Existing events are not replayed.</Notice>
      <Confirm
        open={Boolean(deleting)}
        onOpenChange={(v) => !v && setDeleting(null)}
        title="Delete trigger?"
        description="The trigger will stop creating new jobs. A trigger with a running job cannot be deleted."
        confirmLabel="Delete"
        pending={busy}
        onConfirm={() => void remove()}
      />
    </div>
  );
}

function TriggerForm({
  agentKey, role, value, busy, setBusy, onCancel, onSaved,
}: {
  agentKey: string;
  role: string;
  value: Trigger | null;
  busy: boolean;
  setBusy: (v: boolean) => void;
  onCancel: () => void;
  onSaved: () => Promise<void>;
}) {
  const [form, setForm] = useState({
    event: value?.event ?? "finding.created",
    message: value?.message ?? "",
    enabled: value?.enabled ?? false,
    interval_seconds: value?.interval_seconds ?? 600,
  });
  const [filters, setFilters] = useState(JSON.stringify(value?.filters ?? {}, null, 2));
  const [error, setError] = useState<string | null>(null);
  const events = role === "reporter" ? ["finding.created"] : ["finding.created", "task.created", "task.completed", "task.timeout", "tool.called", "interval"];

  async function save(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const parsed = JSON.parse(filters);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Filters must be a JSON object.");
      await systemRequest(`agents/${agentKey}/triggers${value ? `/${value.id}` : ""}`, {
        method: value ? "PUT" : "POST",
        body: JSON.stringify({ ...form, interval_seconds: form.event === "interval" ? form.interval_seconds : null, filters: parsed }),
      });
      toast.success(value ? "Trigger saved" : "Trigger created");
      await onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} className="space-y-4 rounded-xl border border-brand/30 bg-brand-subtle/30 p-5">
      <h3 className="text-sm font-semibold">{value ? "Edit trigger" : "New trigger"}</h3>
      <ErrorText message={error} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Event">
          <Select className="w-full" value={form.event} onChange={(e) => setForm((f) => ({ ...f, event: e.target.value }))} options={events.map((v) => ({ value: v, label: v }))} />
        </Field>
        {form.event === "interval" && (
          <Field label="Interval (seconds)">
            <Input type="number" required min={10} value={form.interval_seconds} onChange={(e) => setForm((f) => ({ ...f, interval_seconds: Number(e.target.value) }))} />
          </Field>
        )}
      </div>
      <Field label="Agent instruction">
        <Textarea required rows={3} maxLength={20000} value={form.message} placeholder="Review the event and summarize the recorded evidence." onChange={(e) => setForm((f) => ({ ...f, message: e.target.value }))} />
      </Field>
      <Field label="Event filters" hint="Optional JSON · severity, tool_names, task_id">
        <Textarea rows={3} className="font-mono text-xs" spellCheck={false} value={filters} onChange={(e) => setFilters(e.target.value)} />
      </Field>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Checkbox checked={form.enabled} onChange={(enabled) => setForm((f) => ({ ...f, enabled }))} label="Enable trigger" />
        <div className="flex gap-2">
          <Button disabled={busy} onClick={onCancel}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={busy}>
            Save trigger
          </Button>
        </div>
      </div>
    </form>
  );
}
