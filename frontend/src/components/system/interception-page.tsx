"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { Bot, ListFilter, Plus, ShieldAlert } from "lucide-react";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { InterceptRule, InterceptRuleInput } from "@/lib/system-types";
import {
  Button, Confirm, ErrorMessage, Field, FormFooter, Input,
  Select, Sheet, Tag, Textarea, Toggle, ToggleRow,
} from "./system-ui";
import {
  GovernanceEmpty, GovernanceHeading, GovernanceTable, GovernanceTabs,
  RuleActions, RuleToolbar, usePolicyRules,
} from "./governance-ui";
import styles from "./system.module.css";
import css from "./governance.module.css";

const blank: InterceptRuleInput = {
  name: "", enabled: true, priority: 0, match_target: "tool_name", match_type: "string",
  pattern: "", action: "deny", message: "", timeout_enabled: true, timeout_seconds: 60,
  timeout_action: "deny",
};
const actions = [
  { value: "allow", label: "Allow" },
  { value: "deny", label: "Deny" },
  { value: "ask", label: "Ask for approval" },
] as const;
const actionTone = { allow: "green", deny: "red", ask: "amber" } as const;
const matchTargets = [
  { value: "tool_name", label: "Tool name" },
  { value: "tool_input", label: "Tool input (JSON)" },
];
const matchTypes = [
  { value: "string", label: "Contains text" },
  { value: "regex", label: "Regular expression (RE2)" },
];
type ToolScope = { tools: string[] | null; available: string[] };
const scopePath = "intercept/scope";

export function InterceptionPage() {
  const rules = usePolicyRules<InterceptRule>("intercept/rules");
  const [editing, setEditing] = useState<InterceptRule | "new" | null>(null);
  const [deleting, setDeleting] = useState<InterceptRule | null>(null);
  const [scope, setScope] = useState<ToolScope | null>(null);
  const [scopeError, setScopeError] = useState<string | null>(null);
  const [openScope, setOpenScope] = useState(false);

  useEffect(() => {
    systemRequest<ToolScope>(scopePath).then(setScope)
      .catch((error: Error) => setScopeError(error.message));
  }, []);

  function save(form: InterceptRuleInput) {
    const id = editing && editing !== "new" ? editing.id : undefined;
    void rules.mutate(id ? "PUT" : "POST", id, form, () => setEditing(null));
  }

  return <div className={css.page}>
    <GovernanceHeading icon={<ShieldAlert size={20} />} title="Interception rules"
      description="Control what happens before an agent runs a tool. The highest-priority matching rule takes effect." />
    <div className={css.strip}>
      <div className={css.inline}>
        <ListFilter size={16} />
        <strong>Interception scope</strong>
        {scope && <Tag tone={scope.tools?.length === 0 ? "amber" : "neutral"}>
          {scope.tools === null ? "All tools" : scope.tools.length + " tools"}
        </Tag>}
        <span className={css.muted}>
          {scope?.tools?.length === 0 ? "No tools are currently checked." : "Rules apply to tools in this scope."}
        </span>
      </div>
      <Button disabled={!scope} onClick={() => setOpenScope(true)}><ListFilter size={14} /> Configure tools</Button>
    </div>
    <ErrorMessage message={scopeError} />
    <GovernanceTabs label="Interception settings" tabs={[
      {
        key: "rules", label: "Rules", content: <>
          <RuleToolbar help="Higher numbers run first. Ties follow creation order."
            loading={rules.loading || rules.busy} onRefresh={() => void rules.reload()} onAdd={() => setEditing("new")} />
          <ErrorMessage message={rules.error} />
          <div className={css.panel}>
            {rules.rows?.length ? <GovernanceTable label="Interception rules"
              headers={["Priority", "Name", "Match target", "Type", "Pattern", "Action", "Enabled", "Actions"]}>
              {rules.rows.map((rule) => <tr key={rule.id} data-disabled={!rule.enabled}>
                <td><code>{rule.priority}</code></td><td>{rule.name}</td>
                <td>{rule.match_target === "tool_name" ? "Tool name" : "Tool input"}</td>
                <td>{rule.match_type === "regex" ? "Regex" : "Contains"}</td>
                <td><code className={css.pattern} title={rule.pattern}>{rule.pattern}</code></td>
                <td><Tag tone={actionTone[rule.action]}>{actions.find((action) => action.value === rule.action)?.label}</Tag></td>
                <td><Toggle checked={rule.enabled} label={"Enable " + rule.name} disabled={rules.busy || rules.loading}
                  onChange={(enabled) => void rules.mutate("PATCH", rule.id, { enabled })} /></td>
                <td><RuleActions name={rule.name} busy={rules.busy || rules.loading}
                  onEdit={() => setEditing(rule)} onDelete={() => setDeleting(rule)} /></td>
              </tr>)}
            </GovernanceTable> : <GovernanceEmpty icon={<ShieldAlert />}
              title={rules.loading ? "Loading interception rules…" : rules.error ? "Interception rules unavailable" : "No interception rules"}>
              {rules.rows && <Button onClick={() => setEditing("new")}><Plus size={14} /> Add the first rule</Button>}
            </GovernanceEmpty>}
          </div>
          <Link href="/system/approvals" className={styles.textButton}>View approval records</Link>
        </>,
      },
      {
        key: "judge", label: "LLM Judge", content:
          <div className={css.panel}>
            <div className={css.sectionHead}><span className={css.inline}><Bot size={16} /> LLM fallback review</span><Tag>Unavailable</Tag></div>
            <div className={css.settingsBody}>
              <p className={css.notice}>Dream currently uses rule matching and manual approval. Configure an Ask rule to send a matching tool call to Approval records.</p>
            </div>
          </div>,
      },
    ]} />
    <Sheet compact open={editing !== null} onClose={() => setEditing(null)} pending={rules.busy}
      title={editing === "new" ? "Add interception rule" : "Edit interception rule"}
      description="Match a tool name or input, then choose how Dream handles the call.">
      {editing && <RuleEditor key={editing === "new" ? "new" : editing.id} rule={editing}
        busy={rules.busy} onSave={save} onClose={() => setEditing(null)} />}
    </Sheet>
    <Confirm open={deleting !== null} onClose={() => setDeleting(null)} pending={rules.busy}
      title="Delete interception rule?"
      description={deleting?.name ?? ""}
      onConfirm={() => {
        if (deleting) void rules.mutate("DELETE", deleting.id, undefined, () => setDeleting(null));
      }} />
    {openScope && scope && <ScopeEditor scope={scope} onClose={() => setOpenScope(false)}
      onSave={(tools) => {
        setScope({ ...scope, tools });
        setOpenScope(false);
      }} />}
  </div>;
}

function ScopeEditor({ scope, onClose, onSave }: {
  scope: ToolScope; onClose: () => void; onSave: (tools: string[] | null) => void;
}) {
  const [all, setAll] = useState(scope.tools === null);
  const [selected, setSelected] = useState(() => new Set(scope.tools ?? scope.available));
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tools = [...new Set([...scope.available, ...(scope.tools ?? [])])].sort();

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const result = await putSystem<{ tools: string[] | null }>(scopePath, {
        tools: all ? null : [...selected],
      });
      onSave(result.tools);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <Sheet compact open onClose={onClose} pending={busy} title="Configure interception scope"
    description="Choose which tool calls are checked against interception rules.">
    <form className={styles.editor} onSubmit={submit}>
      <div className={styles.editorBody}>
        <ErrorMessage message={error} />
        <ToggleRow checked={all} onChange={setAll} label="All tools"
          description="Include built-in tools, MCP tools and tools registered later." />
        {!all && <>
          <Input aria-label="Search tools" value={query} onChange={(event) => setQuery(event.target.value)}
            placeholder="Search tools…" />
          <div className={css.sheetList}>
            {tools.filter((tool) => tool.toLowerCase().includes(query.toLowerCase())).map((tool) => (
              <div key={tool} className={css.checkRow}>
                <code>{tool}</code>
                <Toggle checked={selected.has(tool)} label={"Intercept " + tool} onChange={(enabled) => {
                  setSelected((previous) => {
                    const next = new Set(previous);
                    if (enabled) next.add(tool);
                    else next.delete(tool);
                    return next;
                  });
                }} />
              </div>
            ))}
          </div>
        </>}
      </div>
      <FormFooter pending={busy} onCancel={onClose} />
    </form>
  </Sheet>;
}

function RuleEditor({ rule, busy, onSave, onClose }: {
  rule: InterceptRule | "new";
  busy: boolean;
  onSave: (input: InterceptRuleInput) => void;
  onClose: () => void;
}) {
  const [form, setForm] = useState<InterceptRuleInput>(() => {
    if (rule === "new") return blank;
    const { id: _id, ...values } = rule;
    return values;
  });
  const [priority, setPriority] = useState(String(form.priority));
  const [seconds, setSeconds] = useState(String(form.timeout_seconds));
  const showTimeout = form.action === "ask" && form.timeout_enabled;
  function set<K extends keyof InterceptRuleInput>(key: K, value: InterceptRuleInput[K]) {
    setForm((previous) => ({ ...previous, [key]: value }));
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSave({
      ...form,
      priority: Number(priority),
      timeout_seconds: showTimeout ? Number(seconds) : form.timeout_seconds,
    });
  }
  return (
    <form className={styles.editor} onSubmit={submit}>
      <div className={styles.editorBody}>
        <Field label="Rule name">
          <Input required maxLength={120} value={form.name} onChange={(e) => set("name", e.target.value)} />
        </Field>
        <div className={styles.formGrid}>
          <Field label="Match target">
            <Select label="Match target" value={form.match_target} options={matchTargets}
              onValueChange={(value) => set("match_target", value as InterceptRuleInput["match_target"])} />
          </Field>
          <Field label="Match type">
            <Select label="Match type" value={form.match_type} options={matchTypes}
              onValueChange={(value) => set("match_type", value as InterceptRuleInput["match_type"])} />
          </Field>
          <Field label="Action">
            <Select label="Action" value={form.action} options={[...actions]}
              onValueChange={(value) => set("action", value as InterceptRuleInput["action"])} />
          </Field>
          <Field label="Priority">
            <Input type="number" required min={-2147483648} max={2147483647} value={priority}
              onChange={(e) => setPriority(e.target.value)} />
          </Field>
        </div>
        <div className={styles.formDivider} />
        <Field label="Pattern" hint="Matching is case-sensitive. Tool input is matched against compact JSON.">
          <Input required maxLength={4096} value={form.pattern} onChange={(e) => set("pattern", e.target.value)} />
        </Field>
        <Field label="Message (optional)">
          <Textarea rows={3} maxLength={4000} value={form.message} onChange={(e) => set("message", e.target.value)} />
        </Field>
        <ToggleRow label="Enabled" checked={form.enabled} onChange={(value) => set("enabled", value)} />
        {form.action === "ask" && <ToggleRow label="Approval timeout"
          description="Apply a decision automatically when the wait expires."
          checked={form.timeout_enabled} onChange={(value) => set("timeout_enabled", value)} />}
        {showTimeout && <div className={styles.formGrid}>
          <Field label="Timeout (seconds)">
            <Input type="number" required min={1} max={86400} value={seconds}
              onChange={(e) => setSeconds(e.target.value)} />
          </Field>
          <Field label="On timeout">
            <Select label="On timeout" value={form.timeout_action} options={[
              { value: "deny", label: "Deny" }, { value: "allow", label: "Allow" },
            ]} onValueChange={(value) => set("timeout_action", value as InterceptRuleInput["timeout_action"])} />
          </Field>
        </div>}
      </div>
      <FormFooter pending={busy} onCancel={onClose} label={rule === "new" ? "Create rule" : "Save changes"} />
    </form>
  );
}
