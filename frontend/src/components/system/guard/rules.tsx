"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Ban, Check, HelpCircle, Pencil, Plus, RefreshCw, SlidersHorizontal, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button, Card, Checkbox, Confirm, Dialog, Empty, ErrorText, Field, Input, Select, Switch, Textarea } from "@/components/ui";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { InterceptAction, InterceptRule, InterceptRuleInput } from "@/lib/system-types";
import { cn } from "@/lib/utils";
import { Chip } from "../shared";

const BLANK: InterceptRuleInput = {
  name: "", enabled: true, priority: 0, match_target: "tool_name", match_type: "string", pattern: "", action: "deny", message: "", timeout_enabled: true, timeout_seconds: 60, timeout_action: "deny",
};
const ACTION: Record<InterceptAction, { label: string; verb: string; icon: typeof Check; chip: string; dot: string }> = {
  allow: { label: "Allow", verb: "allowed", icon: Check, chip: "bg-emerald-50 text-emerald-700 ring-emerald-200", dot: "bg-emerald-500" },
  deny: { label: "Deny", verb: "blocked", icon: Ban, chip: "bg-red-50 text-red-700 ring-red-200", dot: "bg-red-500" },
  ask: { label: "Ask", verb: "held for approval", icon: HelpCircle, chip: "bg-amber-50 text-amber-700 ring-amber-200", dot: "bg-amber-500" },
};
const ruleSentence = (r: InterceptRule) =>
  `When a tool's ${r.match_target === "tool_name" ? "name" : "input"} ${r.match_type === "regex" ? "matches regex" : "contains"} this, ${ACTION[r.action].verb === "held for approval" ? "ask first" : ACTION[r.action].verb}`;

type Scope = { tools: string[] | null; available: string[] };

export function GuardRules() {
  const [rules, setRules] = useState<InterceptRule[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<InterceptRule | "new" | null>(null);
  const [deleting, setDeleting] = useState<InterceptRule | null>(null);
  const [scope, setScope] = useState<Scope | null>(null);
  const [scopeOpen, setScopeOpen] = useState(false);

  const load = async () => {
    try {
      setRules(await systemRequest<InterceptRule[]>("intercept/rules"));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  useEffect(() => {
    void load();
    systemRequest<Scope>("intercept/scope").then(setScope).catch(() => {});
  }, []);

  async function mutate(method: "POST" | "PUT" | "PATCH" | "DELETE", id: string | undefined, body: unknown, after?: () => void) {
    setBusy(true);
    try {
      await systemRequest(id ? `intercept/rules/${id}` : "intercept/rules", { method, body: body === undefined ? undefined : JSON.stringify(body) });
      after?.();
      await load();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const sorted = [...(rules ?? [])].sort((a, b) => b.priority - a.priority || Number(a.id) - Number(b.id));

  return (
    <div className="space-y-4">
      {/* Scope strip */}
      <Card className="flex flex-wrap items-center gap-3 px-4 py-2.5">
        <SlidersHorizontal className="h-4 w-4 text-muted-foreground" />
        <span className="text-sm font-medium">Checked tools</span>
        {scope && <Chip tone={scope.tools?.length === 0 ? "amber" : "slate"}>{scope.tools === null ? "All tools" : `${scope.tools.length} selected`}</Chip>}
        <span className="text-xs text-muted-foreground">{scope?.tools?.length === 0 ? "No tool is checked — rules do nothing until you pick tools." : "Only these tools are checked against the rules below."}</span>
        <span className="flex-1" />
        <Button size="sm" disabled={!scope} onClick={() => setScopeOpen(true)}>
          Configure
        </Button>
      </Card>

      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">Higher priority wins. The first matching rule decides what happens before the tool runs.</p>
        <div className="flex gap-2">
          <Button size="sm" onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </Button>
          <Button size="sm" variant="primary" onClick={() => setEditing("new")}>
            <Plus className="h-3.5 w-3.5" /> Add rule
          </Button>
        </div>
      </div>
      <ErrorText message={error} />

      {sorted.length ? (
        <ul className="space-y-2">
          {sorted.map((rule) => {
            const meta = ACTION[rule.action];
            return (
              <li key={rule.id}>
                <Card className={cn("flex items-center gap-3 px-4 py-3", !rule.enabled && "opacity-55")}>
                  <span className={cn("inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ring-1 ring-inset", meta.chip)} title={meta.label}>
                    <meta.icon className="h-4 w-4" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-sm font-medium">{rule.name}</span>
                      <span className="shrink-0 rounded bg-slate-100 px-1.5 font-mono text-[10px] text-slate-500" title="Priority">
                        P{rule.priority}
                      </span>
                      {rule.action === "ask" && rule.timeout_enabled && (
                        <Chip>auto-{rule.timeout_action} after {rule.timeout_seconds}s</Chip>
                      )}
                    </div>
                    <p className="truncate text-xs text-muted-foreground">
                      {ruleSentence(rule)}: <code className="font-mono text-foreground/80">{rule.pattern}</code>
                    </p>
                  </div>
                  <Switch size="sm" checked={rule.enabled} disabled={busy} label={`Enable ${rule.name}`} onChange={(enabled) => void mutate("PATCH", rule.id, { enabled })} />
                  <Button size="icon" variant="ghost" aria-label={`Edit ${rule.name}`} onClick={() => setEditing(rule)}>
                    <Pencil className="h-3.5 w-3.5" />
                  </Button>
                  <Button size="icon" variant="ghost" aria-label={`Delete ${rule.name}`} onClick={() => setDeleting(rule)}>
                    <Trash2 className="h-3.5 w-3.5 text-danger" />
                  </Button>
                </Card>
              </li>
            );
          })}
        </ul>
      ) : (
        <Card>
          <Empty title={rules ? "No rules yet" : "Loading rules…"}>
            {rules && "Every tool runs freely until you add a rule."}
          </Empty>
        </Card>
      )}

      {editing && (
        <RuleDialog
          rule={editing}
          busy={busy}
          onClose={() => setEditing(null)}
          onSave={(form) => void mutate(editing === "new" ? "POST" : "PUT", editing === "new" ? undefined : editing.id, form, () => setEditing(null))}
        />
      )}
      <Confirm
        open={Boolean(deleting)}
        onOpenChange={(v) => !v && setDeleting(null)}
        title="Delete rule?"
        description={deleting?.name ?? ""}
        confirmLabel="Delete"
        pending={busy}
        onConfirm={() => deleting && void mutate("DELETE", deleting.id, undefined, () => setDeleting(null))}
      />
      {scopeOpen && scope && <ScopeDialog scope={scope} onClose={() => setScopeOpen(false)} onSaved={(tools) => { setScope({ ...scope, tools }); setScopeOpen(false); }} />}
    </div>
  );
}

function RuleDialog({ rule, busy, onClose, onSave }: { rule: InterceptRule | "new"; busy: boolean; onClose: () => void; onSave: (form: InterceptRuleInput) => void }) {
  const [form, setForm] = useState<InterceptRuleInput>(() => (rule === "new" ? BLANK : (({ id: _id, ...rest }) => rest)(rule)));
  const set = <K extends keyof InterceptRuleInput>(k: K, v: InterceptRuleInput[K]) => setForm((f) => ({ ...f, [k]: v }));
  const askTimeout = form.action === "ask" && form.timeout_enabled;
  function submit(e: FormEvent) {
    e.preventDefault();
    onSave(form);
  }
  return (
    <Dialog open size="lg" onOpenChange={(v) => !v && !busy && onClose()} title={rule === "new" ? "Add rule" : "Edit rule"} description="Match a tool call, then choose what Guard does before it runs.">
      <form onSubmit={submit} className="space-y-5">
        <Field label="Name">
          <Input required maxLength={120} value={form.name} placeholder="Block destructive shell commands" onChange={(e) => set("name", e.target.value)} />
        </Field>

        {/* What happens — the key choice, as big buttons. */}
        <Field label="When it matches">
          <div className="grid grid-cols-3 gap-2">
            {(["allow", "deny", "ask"] as InterceptAction[]).map((a) => {
              const meta = ACTION[a];
              return (
                <button
                  key={a}
                  type="button"
                  onClick={() => set("action", a)}
                  className={cn("flex items-center gap-2 rounded-lg border px-3 py-2.5 text-left transition-colors", form.action === a ? cn(meta.chip, "ring-2") : "border-border hover:bg-muted/50")}
                >
                  <meta.icon className="h-4 w-4 shrink-0" />
                  <span className="text-sm font-medium">{meta.label}</span>
                </button>
              );
            })}
          </div>
        </Field>

        <div className="grid gap-4 sm:grid-cols-[1fr_1fr_120px]">
          <Field label="Look at">
            <Select value={form.match_target} onChange={(e) => set("match_target", e.target.value as InterceptRuleInput["match_target"])} className="w-full" options={[{ value: "tool_name", label: "Tool name" }, { value: "tool_input", label: "Tool input (JSON)" }]} />
          </Field>
          <Field label="Match">
            <Select value={form.match_type} onChange={(e) => set("match_type", e.target.value as InterceptRuleInput["match_type"])} className="w-full" options={[{ value: "string", label: "Contains text" }, { value: "regex", label: "Regular expression" }]} />
          </Field>
          <Field label="Priority" hint="high first">
            <Input type="number" required value={form.priority} onChange={(e) => set("priority", Number(e.target.value))} />
          </Field>
        </div>
        <Field label="Pattern" help="Case-sensitive. Tool input is matched against its compact JSON.">
          <Input required maxLength={4096} className="font-mono" spellCheck={false} value={form.pattern} placeholder={form.match_target === "tool_name" ? "Bash" : "rm -rf"} onChange={(e) => set("pattern", e.target.value)} />
        </Field>
        <Field label="Message" hint="Optional — shown on the approval card">
          <Textarea rows={2} maxLength={4000} value={form.message} onChange={(e) => set("message", e.target.value)} />
        </Field>

        {form.action === "ask" && (
          <div className="space-y-3 rounded-lg border border-border bg-muted/40 p-3">
            <Checkbox checked={form.timeout_enabled} onChange={(v) => set("timeout_enabled", v)} label="Decide automatically if nobody answers in time" />
            {askTimeout && (
              <div className="grid grid-cols-2 gap-3">
                <Field label="Wait (seconds)">
                  <Input type="number" required min={1} max={86400} value={form.timeout_seconds} onChange={(e) => set("timeout_seconds", Number(e.target.value))} />
                </Field>
                <Field label="Then">
                  <Select value={form.timeout_action} onChange={(e) => set("timeout_action", e.target.value as InterceptRuleInput["timeout_action"])} className="w-full" options={[{ value: "deny", label: "Deny" }, { value: "allow", label: "Allow" }]} />
                </Field>
              </div>
            )}
          </div>
        )}

        <div className="flex items-center justify-between gap-3 border-t border-border pt-4">
          <Checkbox checked={form.enabled} onChange={(v) => set("enabled", v)} label="Enabled" />
          <div className="flex gap-2">
            <Button disabled={busy} onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={busy} disabled={!form.name.trim() || !form.pattern.trim()}>
              {rule === "new" ? "Create rule" : "Save changes"}
            </Button>
          </div>
        </div>
      </form>
    </Dialog>
  );
}

function ScopeDialog({ scope, onClose, onSaved }: { scope: Scope; onClose: () => void; onSaved: (tools: string[] | null) => void }) {
  const tools = [...new Set([...scope.available, ...(scope.tools ?? [])])].sort();
  const [all, setAll] = useState(scope.tools === null);
  const [selected, setSelected] = useState<Set<string>>(() => new Set(scope.tools ?? scope.available));
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const result = await putSystem<{ tools: string[] | null }>("intercept/scope", { tools: all ? null : [...selected] });
      onSaved(result.tools);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog open size="lg" onOpenChange={(v) => !v && !busy && onClose()} title="Checked tools" description="Only the tool calls you pick here are checked against the rules.">
      <form onSubmit={submit} className="space-y-4">
        <ErrorText message={error} />
        <label className="flex items-center justify-between rounded-lg border border-border px-3 py-2.5">
          <span>
            <span className="text-sm font-medium">All tools</span>
            <span className="block text-xs text-muted-foreground">Includes built-in, MCP and tools added later.</span>
          </span>
          <Switch checked={all} onChange={setAll} label="Check all tools" />
        </label>
        {!all && (
          <>
            <Input aria-label="Search tools" value={query} placeholder="Search tools" onChange={(e) => setQuery(e.target.value)} />
            <ul className="max-h-[42vh] divide-y divide-border overflow-y-auto rounded-lg border border-border">
              {tools.filter((t) => t.toLowerCase().includes(query.toLowerCase())).map((t) => (
                <li key={t} className="flex items-center justify-between px-3 py-2">
                  <code className="text-xs">{t}</code>
                  <Switch
                    size="sm"
                    checked={selected.has(t)}
                    label={`Check ${t}`}
                    onChange={(on) =>
                      setSelected((s) => {
                        const next = new Set(s);
                        if (on) next.add(t);
                        else next.delete(t);
                        return next;
                      })
                    }
                  />
                </li>
              ))}
            </ul>
            <p className="text-xs text-muted-foreground">{selected.size} of {tools.length} tools checked</p>
          </>
        )}
        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <Button disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={busy}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
