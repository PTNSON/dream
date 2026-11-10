"use client";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { PlusIcon } from "@phosphor-icons/react/dist/csr/Plus";
import { PencilSimpleIcon } from "@phosphor-icons/react/dist/csr/PencilSimple";
import { TrashIcon } from "@phosphor-icons/react/dist/csr/Trash";
import { systemRequest, putSystem } from "@/lib/system-client";
import type { Trigger } from "@/lib/system-types";
import {
  Button,
  Tag,
  Toggle,
  ToggleRow,
  Field,
  Input,
  Textarea,
  Select,
  ErrorMessage,
  Empty,
  Confirm,
  Notice,
} from "./system-ui";
import styles from "./system.module.css";
export function AgentTriggers({
  agentKey,
  role,
  busy,
  setBusy,
}: {
  agentKey: string;
  role: string;
  busy: boolean;
  setBusy: (v: boolean) => void;
}) {
  const [triggers, setTriggers] = useState<Trigger[]>([]),
    [error, setError] = useState<string | null>(null),
    [loading, setLoading] = useState(true),
    [editing, setEditing] = useState<Trigger | "new" | null>(null),
    [deleting, setDeleting] = useState<Trigger | null>(null);
  const load = useCallback(async () => {
    setLoading(true);
    try {
      setTriggers(
        await systemRequest<Trigger[]>(`agents/${agentKey}/triggers`),
      );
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
  const payload = (t: Trigger) => ({
    event: t.event,
    message: t.message,
    enabled: t.enabled,
    filters: t.filters,
    interval_seconds: t.interval_seconds,
  });
  async function toggle(t: Trigger, enabled: boolean) {
    setBusy(true);
    try {
      await putSystem(`agents/${agentKey}/triggers/${t.id}`, {
        ...payload(t),
        enabled,
      });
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
      await systemRequest(`agents/${agentKey}/triggers/${deleting.id}`, {
        method: "DELETE",
      });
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
    <div className={styles.editorBody}>
      <div className={styles.bindingToolbar}>
        <span className={styles.muted}>
          Run this agent in response to an event.
        </span>
        <Button onClick={() => setEditing("new")} disabled={busy || !!editing}>
          <PlusIcon size={14} />
          Add trigger
        </Button>
      </div>
      <ErrorMessage message={error} />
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
        <p className={styles.muted}>Loading triggers…</p>
      ) : !triggers.length && !editing ? (
        <Empty title="No triggers configured">
          Create a trigger to invoke this agent when a supported event occurs.
        </Empty>
      ) : (
        triggers.map((t) => (
          <article key={t.id} className={styles.triggerCard}>
            <div className={styles.triggerHead}>
              <div className={styles.actions}>
                <Tag>{t.event}</Tag>
                {t.interval_seconds && (
                  <span className={styles.muted}>
                    Every {t.interval_seconds}s
                  </span>
                )}
              </div>
              <div className={styles.inlineActions}>
                <Toggle
                  checked={t.enabled}
                  onChange={(v) => void toggle(t, v)}
                  label={`Enable ${t.event} trigger ${t.id}`}
                  disabled={busy}
                />
                <button
                  className={styles.iconButton}
                  aria-label={`Edit trigger ${t.id}`}
                  onClick={() => setEditing(t)}
                  disabled={busy}
                >
                  <PencilSimpleIcon size={15} />
                </button>
                <button
                  className={styles.iconButton}
                  data-danger
                  aria-label={`Delete trigger ${t.id}`}
                  onClick={() => setDeleting(t)}
                  disabled={busy}
                >
                  <TrashIcon size={15} />
                </button>
              </div>
            </div>
            <p>{t.message}</p>
            {Object.keys(t.filters).length > 0 && (
              <code className={styles.cardKey}>
                {JSON.stringify(t.filters)}
              </code>
            )}
          </article>
        ))
      )}
      <div style={{ marginTop: 18 }}>
        <Notice>
          New or edited triggers apply to future events. Existing events are not
          replayed.
        </Notice>
      </div>
      <Confirm
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title="Delete trigger?"
        description="The trigger will stop creating new jobs. A trigger with a running job cannot be deleted."
        pending={busy}
        onConfirm={() => void remove()}
      />
    </div>
  );
}
function TriggerForm({
  agentKey,
  role,
  value,
  busy,
  setBusy,
  onCancel,
  onSaved,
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
    }),
    [filters, setFilters] = useState(
      JSON.stringify(value?.filters ?? {}, null, 2),
    ),
    [error, setError] = useState<string | null>(null);
  async function save(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const parsed = JSON.parse(filters);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
        throw new Error("Filters must be a JSON object.");
      await systemRequest(
        `agents/${agentKey}/triggers${value ? `/${value.id}` : ""}`,
        {
          method: value ? "PUT" : "POST",
          body: JSON.stringify({
            ...form,
            interval_seconds:
              form.event === "interval" ? form.interval_seconds : null,
            filters: parsed,
          }),
        },
      );
      toast.success(value ? "Trigger saved" : "Trigger created");
      await onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const events =
    role === "reporter"
      ? ["finding.created"]
      : [
          "finding.created",
          "task.created",
          "task.completed",
          "task.timeout",
          "tool.called",
          "interval",
        ];
  return (
    <form className={styles.triggerCard} onSubmit={(e) => void save(e)}>
      <h3 className={styles.formSection}>
        {value ? "Edit trigger" : "New trigger"}
      </h3>
      <ErrorMessage message={error} />
      <Field label="Event">
        <Select
          label="Trigger event"
          value={form.event}
          onValueChange={(event) => setForm((f) => ({ ...f, event }))}
          options={events.map((event) => ({ value: event, label: event }))}
        />
      </Field>
      {form.event === "interval" && (
        <Field label="Interval (seconds)">
          <Input
            type="number"
            required
            min={10}
            value={form.interval_seconds}
            onChange={(e) =>
              setForm((f) => ({
                ...f,
                interval_seconds: Number(e.target.value),
              }))
            }
          />
        </Field>
      )}
      <Field label="Agent instruction">
        <Textarea
          required
          maxLength={20000}
          value={form.message}
          onChange={(e) => setForm((f) => ({ ...f, message: e.target.value }))}
          placeholder="Review the event and summarize the recorded evidence."
        />
      </Field>
      <Field
        label="Event filters"
        hint={
          "Optional JSON object. Supports severity, tool_names and task_id."
        }
      >
        <Textarea
          className={styles.codeEditor}
          value={filters}
          onChange={(e) => setFilters(e.target.value)}
          rows={4}
          spellCheck={false}
        />
      </Field>
      <ToggleRow
        checked={form.enabled}
        onChange={(enabled) => setForm((f) => ({ ...f, enabled }))}
        label="Enable trigger"
        description="Disabled triggers are saved without scheduling jobs."
      />
      <div className={styles.actions} style={{ justifyContent: "flex-end" }}>
        <Button onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
        <Button variant="primary" type="submit" disabled={busy}>
          {busy ? "Saving…" : "Save trigger"}
        </Button>
      </div>
    </form>
  );
}
