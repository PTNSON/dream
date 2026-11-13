"use client";

import { useState, type FormEvent } from "react";
import { Ban, Plus } from "lucide-react";
import { Button, Confirm, ErrorMessage, Field, FormFooter, Input, Select, Sheet, Tag, Textarea, Toggle, ToggleRow } from "./system-ui";
import { GovernanceEmpty, GovernanceHeading, GovernanceTable, RuleActions, RuleToolbar, usePolicyRules } from "./governance-ui";
import styles from "./system.module.css";
import css from "./governance.module.css";

const kinds = [
  { value: "exact_domain", label: "Exact domain", placeholder: "example.org" },
  { value: "exact_ip", label: "Exact IP", placeholder: "192.0.2.10" },
  { value: "exact_url", label: "Exact URL", placeholder: "https://example.org/private" },
  { value: "fuzzy_domain", label: "Domain contains", placeholder: ".example.org" },
  { value: "fuzzy_ip", label: "IP contains", placeholder: "192.0.2." },
  { value: "fuzzy_url", label: "URL contains", placeholder: "/private" },
  { value: "cidr", label: "CIDR", placeholder: "192.0.2.0/24" },
] as const;
type BlockInput = { kind: (typeof kinds)[number]["value"]; enabled: boolean; pattern: string; note: string };
type BlockRule = BlockInput & { id: string };
const blank: BlockInput = { kind: "fuzzy_domain", enabled: true, pattern: "", note: "" };

export function AssetBlockingPage() {
  const rules = usePolicyRules<BlockRule>("asset-blocks");
  const [editing, setEditing] = useState<BlockRule | "new" | null>(null);
  const [deleting, setDeleting] = useState<BlockRule | null>(null);

  function save(values: BlockInput) {
    const id = editing && editing !== "new" ? editing.id : undefined;
    void rules.mutate(id ? "PUT" : "POST", id, values, () => setEditing(null));
  }

  return <div className={css.page}>
    <GovernanceHeading icon={<Ban size={20} />} title="Asset blocking"
      description="Keep matching assets out of the discovery graph when agents report them." />
    <RuleToolbar help="Match domains, IP addresses, URLs or network ranges. Existing graph entries are retained."
      loading={rules.loading || rules.busy} onRefresh={() => void rules.reload()} onAdd={() => setEditing("new")} />
    <ErrorMessage message={rules.error} />
    <div className={css.panel}>
      {rules.rows?.length ? <GovernanceTable label="Asset block rules" headers={["Type", "Pattern", "Note", "Enabled", "Actions"]}>
        {rules.rows.map((rule) => <tr key={rule.id} data-disabled={!rule.enabled}>
          <td><Tag tone={rule.kind === "cidr" ? "blue" : rule.kind.startsWith("fuzzy") ? "amber" : "green"}>
            {kinds.find((kind) => kind.value === rule.kind)?.label}
          </Tag></td>
          <td><code className={css.pattern} title={rule.pattern}>{rule.pattern}</code></td>
          <td className={css.muted}>{rule.note || "—"}</td>
          <td><Toggle checked={rule.enabled} label={"Enable " + rule.pattern} disabled={rules.busy || rules.loading}
            onChange={(enabled) => void rules.mutate("PATCH", rule.id, { enabled })} /></td>
          <td><RuleActions name={rule.pattern} busy={rules.busy || rules.loading}
            onEdit={() => setEditing(rule)} onDelete={() => setDeleting(rule)} /></td>
        </tr>)}
      </GovernanceTable> : <GovernanceEmpty icon={<Ban />}
        title={rules.loading ? "Loading asset block rules…" : rules.error ? "Asset block rules unavailable" : "No asset block rules"}>
        {rules.rows && <Button onClick={() => setEditing("new")}><Plus size={14} /> Add the first rule</Button>}
      </GovernanceEmpty>}
    </div>
    <Sheet compact open={editing !== null} pending={rules.busy} onClose={() => setEditing(null)}
      title={editing === "new" ? "Add asset block rule" : "Edit asset block rule"}
      description="Matching discoveries are rejected before Dream writes them to the graph.">
      {editing && <BlockEditor rule={editing} busy={rules.busy} onSave={save} onClose={() => setEditing(null)} />}
    </Sheet>
    <Confirm open={deleting !== null} onClose={() => setDeleting(null)} pending={rules.busy}
      title="Delete asset block rule?" description={deleting?.pattern ?? ""} onConfirm={() => {
        if (deleting) void rules.mutate("DELETE", deleting.id, undefined, () => setDeleting(null));
      }} />
  </div>;
}

function BlockEditor({ rule, busy, onSave, onClose }: {
  rule: BlockRule | "new"; busy: boolean; onSave: (values: BlockInput) => void; onClose: () => void;
}) {
  const [form, setForm] = useState<BlockInput>(() => {
    if (rule === "new") return blank;
    const { id: _id, ...values } = rule;
    return values;
  });
  const kind = kinds.find((entry) => entry.value === form.kind);
  const hint = form.kind === "cidr" ? "Matches IPs inside this range."
    : form.kind.startsWith("fuzzy") ? "Matches when the field contains this text."
    : "Matches the full value.";
  function submit(event: FormEvent) {
    event.preventDefault();
    onSave(form);
  }

  return <form className={styles.editor} onSubmit={submit}>
    <div className={styles.editorBody}>
      <Field label="Match type">
        <Select label="Match type" value={form.kind} options={[...kinds]}
          onValueChange={(kind) => setForm({ ...form, kind: kind as BlockInput["kind"] })} />
      </Field>
      <Field label="Pattern" hint={hint}>
        <Input required maxLength={2048} value={form.pattern} placeholder={kind?.placeholder}
          onChange={(event) => setForm({ ...form, pattern: event.target.value })} />
      </Field>
      <Field label="Note" hint="Shown to the agent when the rule blocks an asset.">
        <Textarea rows={2} maxLength={1000} value={form.note}
          onChange={(event) => setForm({ ...form, note: event.target.value })} />
      </Field>
      <ToggleRow label="Enabled" checked={form.enabled}
        onChange={(enabled) => setForm({ ...form, enabled })} />
    </div>
    <FormFooter pending={busy} onCancel={onClose} />
  </form>;
}
