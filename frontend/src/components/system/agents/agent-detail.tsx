"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { History, Plus, RotateCcw, Search, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import { Button, Confirm, Empty, ErrorText, Notice, Select, Switch, Textarea } from "@/components/ui";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { AgentBindings, AgentDetail } from "@/lib/system-types";
import { cn } from "@/lib/utils";
import { useSystem } from "../system-context";
import { agentLabel, configBody, descriptions } from "../agent-utils";
import { AgentGlyph, Chip, NO_PROBE } from "../shared";
import { AgentTriggers } from "./agent-triggers";

type Section = "prompt" | "capabilities" | "triggers";

export function AgentDetailPanel({ agentKey, onDeleted }: { agentKey: string; onDeleted: () => void }) {
  const { reload } = useSystem();
  const [agent, setAgent] = useState<AgentDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [section, setSection] = useState<Section>("prompt");
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    systemRequest<AgentDetail>(`agents/${agentKey}`, { signal: controller.signal })
      .then(setAgent)
      .catch((e) => !controller.signal.aborted && setError(e.message));
    return () => controller.abort();
  }, [agentKey]);

  async function saved(next: AgentDetail) {
    setAgent(next);
    await reload();
  }
  async function setEnabled(enabled: boolean) {
    if (!agent) return;
    setBusy(true);
    try {
      await saved(await putSystem<AgentDetail>(`agents/${agent.key}/config`, { ...configBody(agent), enabled }));
      toast.success(`${agentLabel(agent)} ${enabled ? "enabled" : "disabled"}`);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!agent) return;
    setBusy(true);
    try {
      await systemRequest(`agents/${agent.key}`, { method: "DELETE" });
      toast.success("Custom agent deleted");
      setDeleting(false);
      await reload();
      onDeleted();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (error) return <div className="p-8"><ErrorText message={error} /></div>;
  if (!agent) return <Empty title="Loading agent…" />;

  const sections: { key: Section; label: string }[] = [
    { key: "prompt", label: "Prompt" },
    { key: "capabilities", label: "Capabilities" },
    ...(["reporter", "custom"].includes(agent.role) ? [{ key: "triggers" as Section, label: "Triggers" }] : []),
  ];

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-border bg-card px-8 pt-6">
        <div className="flex items-start gap-4">
          <AgentGlyph agentKey={agent.key} role={agent.role} size={44} />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-xl font-semibold tracking-tight">{agentLabel(agent)}</h2>
              <Chip tone={agent.builtin ? "slate" : "brand"}>{agent.builtin ? "Built-in" : "Custom"}</Chip>
              <code className="text-xs text-muted-foreground">{agent.key}</code>
            </div>
            <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
              {agent.description || descriptions[agent.role] || "Custom specialist with explicitly assigned instructions and tools."}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-sm text-muted-foreground">
              {agent.enabled ? "Enabled" : "Disabled"}
              <Switch checked={agent.enabled} disabled={busy} label="Enable agent" onChange={(v) => void setEnabled(v)} />
            </label>
            {!agent.builtin && (
              <Button size="icon" variant="ghost" aria-label="Delete agent" title="Delete agent" disabled={busy} onClick={() => setDeleting(true)}>
                <Trash2 className="h-4 w-4 text-danger" />
              </Button>
            )}
          </div>
        </div>
        <nav className="-mb-px mt-5 flex gap-6" role="tablist">
          {sections.map((s) => (
            <button
              key={s.key}
              role="tab"
              aria-selected={section === s.key}
              onClick={() => setSection(s.key)}
              className={cn(
                "border-b-2 pb-2.5 text-sm transition-colors",
                section === s.key ? "border-brand font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {s.label}
            </button>
          ))}
        </nav>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {/* Keyed so the editor resets to the saved prompt after a save or reset. */}
        {section === "prompt" && <PromptEditor key={agent.prompt_revision} agent={agent} busy={busy} setBusy={setBusy} onSaved={saved} />}
        {section === "capabilities" && <Capabilities agent={agent} busy={busy} setBusy={setBusy} onSaved={saved} />}
        {section === "triggers" && (
          <div className="mx-auto max-w-3xl px-8 py-6">
            <AgentTriggers agentKey={agent.key} role={agent.role} busy={busy} setBusy={setBusy} />
          </div>
        )}
      </div>
      <Confirm
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${agent.name}?`}
        description="This removes the custom agent, its prompt revisions and resource assignments. An agent with saved conversations cannot be deleted."
        confirmLabel="Delete agent"
        pending={busy}
        onConfirm={() => void remove()}
      />
    </div>
  );
}

type EditorProps = { agent: AgentDetail; busy: boolean; setBusy: (v: boolean) => void; onSaved: (a: AgentDetail) => Promise<void> };

/** Bottom bar that appears only while there is something to save. */
function SaveBar({ dirty, busy, label, onDiscard, form }: { dirty: boolean; busy: boolean; label: string; onDiscard: () => void; form?: string }) {
  if (!dirty) return null;
  return (
    <div className="sticky bottom-0 flex items-center justify-between gap-3 border-t border-border bg-card/95 px-8 py-3 backdrop-blur">
      <span className="text-sm text-amber-700">Unsaved changes</span>
      <div className="flex gap-2">
        <Button disabled={busy} onClick={onDiscard}>
          Discard
        </Button>
        <Button type="submit" form={form} variant="primary" loading={busy}>
          {label}
        </Button>
      </div>
    </div>
  );
}

function PromptEditor({ agent, busy, setBusy, onSaved }: EditorProps) {
  const [body, setBody] = useState(agent.prompt);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<{ revision: number; body: string; created_at: string }[]>([]);
  const [reset, setReset] = useState(false);
  useEffect(() => {
    const c = new AbortController();
    systemRequest<typeof history>(`agents/${agent.key}/prompts`, { signal: c.signal }).then(setHistory).catch(() => {});
    return () => c.abort();
  }, [agent.key, agent.prompt_revision]);

  async function save(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const a = await putSystem<AgentDetail>(`agents/${agent.key}/prompt`, { body, expected_revision: agent.prompt_revision });
      await onSaved(a);
      toast.success(`Prompt saved as revision ${a.prompt_revision}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function restore() {
    setBusy(true);
    try {
      const a = await systemRequest<AgentDetail>(`agents/${agent.key}/prompt/reset`, { method: "POST" });
      setBody(a.prompt);
      await onSaved(a);
      setReset(false);
      toast.success("Default prompt restored as a new revision");
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form id="prompt-form" onSubmit={(e) => void save(e)} className="flex min-h-full flex-col">
      <div className="flex flex-1 flex-col gap-3 px-8 py-6">
        <div className="flex flex-wrap items-center gap-2">
          <Chip tone="brand">Revision {agent.prompt_revision}</Chip>
          <span className="text-xs text-muted-foreground">Changes create a new revision and apply to the next invocation.</span>
          <div className="ml-auto flex items-center gap-2">
            {history.length > 0 && (
              <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <History className="h-3.5 w-3.5" />
                <Select
                  aria-label="Load a previous revision"
                  className="h-8 text-xs"
                  value=""
                  onChange={(e) => {
                    const h = history.find((x) => String(x.revision) === e.target.value);
                    if (h) {
                      setBody(h.body);
                      toast.message(`Revision ${h.revision} loaded. Save to publish it.`);
                    }
                  }}
                  options={[
                    { value: "", label: `History (${history.length})` },
                    ...history.map((h) => ({ value: String(h.revision), label: `Revision ${h.revision} · ${new Date(h.created_at).toLocaleString()}` })),
                  ]}
                />
              </label>
            )}
            <Button disabled={busy} onClick={() => setReset(true)}>
              <RotateCcw className="h-3.5 w-3.5" /> Reset to default
            </Button>
          </div>
        </div>
        <ErrorText message={error} />
        <Textarea
          aria-label="System prompt"
          className="min-h-[420px] flex-1 resize-none bg-slate-50 font-mono text-[12.5px] leading-relaxed"
          value={body}
          required
          maxLength={100000}
          spellCheck={false}
          onChange={(e) => setBody(e.target.value)}
        />
        <p className="text-right text-[11px] text-muted-foreground">{body.length.toLocaleString()} characters</p>
      </div>
      <SaveBar form="prompt-form" dirty={body !== agent.prompt} busy={busy} label="Save prompt" onDiscard={() => setBody(agent.prompt)} />
      <Confirm
        open={reset}
        onOpenChange={setReset}
        title="Restore the default prompt?"
        description="A new revision will use the prompt shipped with Dream. Previous revisions remain available. Unsaved edits will be replaced."
        confirmLabel="Restore default"
        danger={false}
        pending={busy}
        onConfirm={() => void restore()}
      />
    </form>
  );
}

type Item = { key: string; name: string; description: string; enabled: boolean };

/** "+ Add" button with a searchable dropdown of items not yet assigned. */
function AddMenu({ items, onAdd, disabled, noun }: { items: Item[]; onAdd: (key: string) => void; disabled: boolean; noun: string }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  const visible = items.filter((i) => `${i.name} ${i.description}`.toLowerCase().includes(query.trim().toLowerCase()));
  return (
    <div ref={box} className="relative" onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      <button
        type="button"
        disabled={disabled || !items.length}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex h-7 items-center gap-1 rounded-full border border-dashed border-slate-300 px-2.5 text-xs text-muted-foreground hover:border-brand hover:text-brand disabled:opacity-50"
      >
        <Plus className="h-3 w-3" /> Add {noun}
      </button>
      {open && (
        <div className="absolute left-0 top-9 z-20 w-[380px] overflow-hidden rounded-lg border border-border bg-card shadow-xl">
          <div className="relative border-b border-border">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
            <input autoFocus value={query} onChange={(e) => setQuery(e.target.value)} placeholder={`Search ${noun}…`} className="h-9 w-full bg-transparent pl-8 pr-3 text-sm focus:outline-none" />
          </div>
          <ul className="max-h-72 overflow-y-auto p-1">
            {visible.map((i) => (
              <li key={i.key}>
                <button
                  type="button"
                  disabled={!i.enabled}
                  onClick={() => {
                    onAdd(i.key);
                    setOpen(false);
                    setQuery("");
                  }}
                  className="w-full rounded-md px-2.5 py-2 text-left hover:bg-accent disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <div className="flex items-center gap-2 text-sm font-medium">
                    <span className="truncate font-mono text-[12.5px]">{i.name}</span>
                    {!i.enabled && <Chip>Unavailable</Chip>}
                  </div>
                  {i.description && <p className="line-clamp-2 text-xs text-muted-foreground">{i.description}</p>}
                </button>
              </li>
            ))}
            {!visible.length && <li className="px-3 py-4 text-center text-xs text-muted-foreground">Nothing to add.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

function Capabilities({ agent, busy, setBusy, onSaved }: EditorProps) {
  const { data } = useSystem();
  const summary = data!.agents.find((a) => a.key === agent.key);
  const initial: AgentBindings = {
    tools: summary?.tools ?? agent.tools,
    skills: agent.skills,
    mcp: summary?.mcp_keys ?? agent.mcp.map((s) => s.key),
  };
  const [bindings, setBindings] = useState<AgentBindings>(initial);
  const [error, setError] = useState<string | null>(null);
  const canProbe = !NO_PROBE.includes(agent.role);

  const catalog: Record<keyof AgentBindings, Item[]> = {
    tools: data!.tools.filter((t) => t.roles.includes(agent.role)).map((t) => ({ key: t.name, name: t.name, description: t.description, enabled: t.enabled })),
    skills: data!.skills.map((s) => ({ key: s.name, name: s.name, description: s.description, enabled: true })),
    mcp: data!.mcp.map((s) => {
      // The managed browser needs a Worker intent and its recording proxy.
      const workerOnly = s.key === "browser" && s.transport === "stdio" && s.command === "playwright-mcp" && agent.role !== "worker";
      return {
        key: s.key,
        name: s.name,
        description: workerOnly ? "Requires a Worker intent and its recording proxy." : s.transport === "stdio" ? [s.command, ...s.args].join(" ") : s.url,
        enabled: s.enabled && !workerOnly,
      };
    }),
  };
  const dirty = (["tools", "skills", "mcp"] as const).some((k) => [...bindings[k]].sort().join() !== [...initial[k]].sort().join());

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const next = await putSystem<AgentDetail>(`agents/${agent.key}/bindings`, bindings);
      setBindings({ tools: next.tools, skills: next.skills, mcp: next.mcp.map((s) => s.key) });
      await onSaved(next);
      toast.success("Capabilities saved");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** `readOnly` lists the assignments without remove/add controls. */
  const group = (kind: keyof AgentBindings, title: string, noun: string, hint: string, readOnly = false) => {
    const assigned = bindings[kind];
    const byKey = new Map(catalog[kind].map((i) => [i.key, i]));
    return (
      <section className="space-y-3 rounded-xl border border-border bg-card p-5">
        <div className="flex items-baseline justify-between gap-3">
          <h3 className="text-sm font-semibold">
            {title} <span className="ml-1 font-normal text-muted-foreground">{assigned.length}</span>
          </h3>
          <p className="text-xs text-muted-foreground">{hint}</p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {assigned.map((key) => {
            const item = byKey.get(key);
            const unavailable = !item?.enabled;
            return (
              <span
                key={key}
                title={unavailable ? (readOnly ? "Unavailable" : "Unavailable — remove before saving") : item?.description}
                className={cn(
                  "inline-flex h-7 items-center gap-1 rounded-full font-mono text-[12px]",
                  readOnly ? "px-2.5" : "pl-2.5 pr-1",
                  unavailable ? "bg-red-50 text-red-700 ring-1 ring-red-200" : "bg-slate-100 text-slate-700",
                )}
              >
                {item?.name ?? key}
                {!readOnly && <button
                  type="button"
                  aria-label={`Remove ${key}`}
                  disabled={busy}
                  onClick={() => setBindings((b) => ({ ...b, [kind]: b[kind].filter((k) => k !== key) }))}
                  className="rounded-full p-0.5 text-slate-400 hover:bg-white hover:text-slate-700"
                >
                  <X className="h-3 w-3" />
                </button>}
              </span>
            );
          })}
          {!readOnly && (
            <AddMenu
              noun={noun}
              disabled={busy}
              items={catalog[kind].filter((i) => !assigned.includes(i.key))}
              onAdd={(key) => setBindings((b) => ({ ...b, [kind]: [...new Set([...b[kind], key])] }))}
            />
          )}
          {readOnly && !assigned.length && <span className="text-xs text-muted-foreground">None</span>}
        </div>
      </section>
    );
  };

  return (
    <form id="capabilities-form" onSubmit={(e) => void save(e)} className="flex min-h-full flex-col">
      <div className="mx-auto w-full max-w-4xl flex-1 space-y-4 px-8 py-6">
        <ErrorText message={error} />
        {group("tools", "Tools", "tool", "Built-in tools of this role · view only", true)}
        {canProbe ? (
          <>
            {group("mcp", "MCP servers", "server", "External tool servers")}
            {group("skills", "Skills", "skill", "Granting a skill also grants the skill reader")}
            {bindings.skills.length > 0 && <Notice>Running a skill's scripts still requires the Bash tool.</Notice>}
          </>
        ) : (
          <p className="rounded-xl border border-dashed border-border px-5 py-4 text-sm text-muted-foreground">
            MCP servers and skills cannot be assigned to the {agentLabel(agent)} role.
          </p>
        )}
      </div>
      <SaveBar form="capabilities-form" dirty={dirty} busy={busy} label="Save capabilities" onDiscard={() => setBindings(initial)} />
    </form>
  );
}
