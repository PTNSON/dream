"use client";

import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Pencil, Plus, RefreshCw, Search, Trash2, Wrench } from "lucide-react";
import { Button, Card, Checkbox, Dialog, Empty, ErrorText, Field, Input, Select, Switch, Textarea } from "@/components/ui";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { AgentDetail, CustomTool, ToolDefinition } from "@/lib/system-types";
import { cn } from "@/lib/utils";
import { Chip, NO_PROBE, PageHeader } from "../shared";
import { useSystem } from "../system-context";

type Kind = CustomTool["kind"];

const BLANK_TOOL: CustomTool = {
  key: "",
  description: "",
  kind: "command",
  exec: {},
  input_schema: {},
  enabled: true,
};

function headerLines(headers: Record<string, string> | undefined): string {
  if (!headers) return "";
  return Object.entries(headers)
    .map(([name, value]) => `${name}: ${value}`)
    .join("\n");
}

function parseHeaders(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const i = line.indexOf(":");
    if (i < 1) throw new Error("Use 'Header: value' on each header line.");
    out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}

export function ToolsPage() {
  const { data, error, loading, reload } = useSystem();
  const [tab, setTab] = useState<"builtin" | "custom">("builtin");
  const [query, setQuery] = useState("");
  const [kindFilter, setKindFilter] = useState<string>("all");
  const [editing, setEditing] = useState<CustomTool | null>(null);
  const [creating, setCreating] = useState(false);
  const [deleting, setDeleting] = useState<CustomTool | null>(null);
  const [inspectBuiltin, setInspectBuiltin] = useState<ToolDefinition | null>(null);
  const [busy, setBusy] = useState(false);
  const [bindingBusy, setBindingBusy] = useState<string | null>(null);

  if (!data) {
    return (
      <div className="space-y-4">
        <PageHeader title="Tools" description="Built-in tools and operator-defined custom tools." />
        <ErrorText message={error} />
        {!error && <Empty title={loading ? "Loading system tools…" : "Tools unavailable"} />}
      </div>
    );
  }

  const { tools, custom_tools: customTools, agents } = data;
  const assignable = agents.filter((a) => !NO_PROBE.includes(a.role));

  const filteredCustom = customTools.filter((t) => {
    const kindOk = kindFilter === "all" || t.kind === kindFilter;
    const textOk = `${t.key} ${t.description} ${t.kind}`.toLowerCase().includes(query.trim().toLowerCase());
    return kindOk && textOk;
  });

  const filteredBuiltin = tools.filter((t) =>
    `${t.name} ${t.description}`.toLowerCase().includes(query.trim().toLowerCase()),
  );

  async function toggleBuiltin(name: string, enabled: boolean) {
    setBusy(true);
    try {
      await systemRequest(`tools/${encodeURIComponent(name)}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled }),
      });
      toast.success(`${name} ${enabled ? "enabled" : "disabled"}`);
      await reload();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to update tool.");
    } finally {
      setBusy(false);
    }
  }

  async function removeCustom() {
    if (!deleting) return;
    setBusy(true);
    try {
      await systemRequest(`custom-tools/${encodeURIComponent(deleting.key)}`, { method: "DELETE" });
      toast.success(`Removed ${deleting.key}`);
      setDeleting(null);
      await reload();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to delete tool.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleAgentBinding(toolKey: string, agentKey: string, assign: boolean) {
    setBindingBusy(`${toolKey}:${agentKey}`);
    try {
      const detail = await systemRequest<AgentDetail>(`agents/${agentKey}`);
      const current = detail.custom_tools.map((t) => t.key);
      const next = assign ? [...new Set([...current, toolKey])] : current.filter((k) => k !== toolKey);
      await putSystem(`agents/${agentKey}/custom-tools`, { tools: next });
      toast.success(`${toolKey} ${assign ? "assigned to" : "removed from"} ${agentKey}`);
      await reload();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to update binding.");
    } finally {
      setBindingBusy(null);
    }
  }

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[1400px] space-y-5 px-6 py-6">
        <PageHeader
          title="Tools"
          description="Built-in tools and operator-defined custom tools (command, script, http, shell) with per-agent bindings."
        >
          <Button size="md" onClick={() => void reload()} disabled={loading}>
            <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} /> Refresh
          </Button>
          <Button
            size="md"
            variant="primary"
            onClick={() => {
              setCreating(true);
              setEditing({ ...BLANK_TOOL });
            }}
          >
            <Plus className="h-4 w-4" /> Add tool
          </Button>
        </PageHeader>

        <ErrorText message={error} />

        <div className="flex flex-wrap items-center gap-3 border-b border-border">
          <button
            type="button"
            onClick={() => setTab("builtin")}
            className={cn(
              "border-b-2 px-3 py-2 text-sm transition-colors",
              tab === "builtin" ? "border-brand font-medium text-brand" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            Built-in tools ({tools.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("custom")}
            className={cn(
              "border-b-2 px-3 py-2 text-sm transition-colors",
              tab === "custom" ? "border-brand font-medium text-brand" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            Custom tools ({customTools.length})
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="relative w-full max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={tab === "builtin" ? "Search built-in tools" : "Search custom tools"}
              className="pl-9"
            />
          </div>
          {tab === "custom" && (
            <div className="flex flex-wrap gap-1.5 text-xs">
              {["all", "command", "script", "http", "shell"].map((k) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setKindFilter(k)}
                  className={cn(
                    "rounded-full border px-2.5 py-1 font-medium capitalize transition-colors",
                    kindFilter === k
                      ? "border-brand bg-brand/10 text-brand"
                      : "border-border bg-card text-muted-foreground hover:text-foreground",
                  )}
                >
                  {k}
                </button>
              ))}
            </div>
          )}
        </div>

      {tab === "custom" ? (
        filteredCustom.length > 0 ? (
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            {filteredCustom.map((t) => (
              <Card key={t.key} className="flex flex-col justify-between p-4">
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <Wrench className="h-3.5 w-3.5 text-muted-foreground" />
                        <strong className="truncate font-mono text-sm">{t.key}</strong>
                        <Chip tone={t.kind === "command" ? "brand" : t.kind === "shell" ? "slate" : "amber"}>{t.kind}</Chip>
                        {!t.enabled && <Chip tone="slate">Disabled</Chip>}
                      </div>
                      <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">{t.description || "No description"}</p>
                    </div>
                    <div className="flex shrink-0 items-center gap-0.5">
                      <Button
                        size="icon"
                        variant="ghost"
                        onClick={() => {
                          setCreating(false);
                          setEditing(t);
                        }}
                        aria-label={`Edit ${t.key}`}
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        size="icon"
                        variant="ghost"
                        onClick={() => setDeleting(t)}
                        aria-label={`Delete ${t.key}`}
                      >
                        <Trash2 className="h-3.5 w-3.5 text-danger" />
                      </Button>
                    </div>
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-border pt-2.5 text-xs">
                  <span className="text-[11px] font-medium text-muted-foreground">Agents:</span>
                  {assignable.map((a) => {
                    const checked = a.custom_tools.includes(t.key);
                    return (
                      <Checkbox
                        key={a.key}
                        checked={checked}
                        disabled={bindingBusy === `${t.key}:${a.key}`}
                        onChange={(v) => void toggleAgentBinding(t.key, a.key, v)}
                        label={a.name}
                      />
                    );
                  })}
                </div>
              </Card>
            ))}
          </div>
        ) : (
          <Empty title="No matching custom tools">
            Create a custom tool with kind="command" to expose a CLI with structured JSON parameters.
          </Empty>
        )
      ) : filteredBuiltin.length > 0 ? (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {filteredBuiltin.map((t) => (
            <Card key={t.name} className="p-4">
              <div className="flex items-start justify-between gap-3">
                <button type="button" onClick={() => setInspectBuiltin(t)} className="min-w-0 flex-1 text-left">
                  <div className="flex items-center gap-2">
                    <strong className="font-mono text-sm">{t.name}</strong>
                    {t.roles.map((r) => (
                      <Chip key={r}>{r}</Chip>
                    ))}
                  </div>
                  <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">{t.description}</p>
                </button>
                <Switch
                  checked={t.enabled}
                  disabled={busy}
                  onChange={(v) => void toggleBuiltin(t.name, v)}
                  label={t.enabled ? "On" : "Off"}
                />
              </div>
            </Card>
          ))}
        </div>
      ) : (
        <Empty title="No built-in tools match your search" />
      )}

      {editing && (
        <CustomToolDialog
          value={editing}
          creating={creating}
          existingKeys={customTools.map((c) => c.key)}
          onClose={() => setEditing(null)}
          onSaved={reload}
        />
      )}

      {deleting && (
        <Dialog open onOpenChange={(v) => !v && setDeleting(null)} title="Delete custom tool" description={`Remove "${deleting.key}"?`}>
          <div className="flex justify-end gap-2">
            <Button onClick={() => setDeleting(null)} disabled={busy}>Cancel</Button>
            <Button variant="danger" loading={busy} onClick={() => void removeCustom()}>Delete</Button>
          </div>
        </Dialog>
      )}

      {inspectBuiltin && (
        <Dialog open onOpenChange={(v) => !v && setInspectBuiltin(null)} size="sheet" title={inspectBuiltin.name} description="Built-in tool schema & description">
          <div className="space-y-4">
            <p className="whitespace-pre-wrap text-xs leading-relaxed text-slate-700">{inspectBuiltin.description}</p>
            <pre className="overflow-x-auto rounded-md border border-border bg-muted/40 p-3 font-mono text-xs">
              {JSON.stringify(inspectBuiltin.input_schema, null, 2)}
            </pre>
          </div>
        </Dialog>
      )}
      </div>
    </div>
  );
}

function CustomToolDialog({
  value, creating, existingKeys, onClose, onSaved,
}: {
  value: CustomTool;
  creating: boolean;
  existingKeys: string[];
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const exec = value.exec as Record<string, unknown>;
  const [key, setKey] = useState(value.key);
  const [kind, setKind] = useState<Kind>(value.kind);
  const [description, setDescription] = useState(value.description);
  const [enabled, setEnabled] = useState(value.enabled);
  const [command, setCommand] = useState(String(exec.command ?? ""));
  const [code, setCode] = useState(String(exec.code ?? ""));
  const [method, setMethod] = useState(String(exec.method ?? "GET"));
  const [url, setUrl] = useState(String(exec.url ?? ""));
  const [headers, setHeaders] = useState(headerLines(exec.headers as Record<string, string> | undefined));
  const [body, setBody] = useState(String(exec.body ?? ""));
  const [schema, setSchema] = useState(
    value.input_schema && Object.keys(value.input_schema).length ? JSON.stringify(value.input_schema, null, 2) : "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (creating && existingKeys.includes(key.trim())) {
        throw new Error("Tool key already exists.");
      }
      let inputSchema: Record<string, unknown> = {};
      if (kind !== "shell" && schema.trim()) {
        try {
          inputSchema = JSON.parse(schema);
        } catch {
          throw new Error("Input schema must be valid JSON.");
        }
      }
      let execSpec: Record<string, unknown> = {};
      if (kind === "command") execSpec = { command };
      else if (kind === "script") execSpec = { code };
      else if (kind === "http") execSpec = { method, url, headers: parseHeaders(headers), body };

      await putSystem("custom-tools", {
        key: key.trim(),
        description,
        kind,
        exec: execSpec,
        input_schema: inputSchema,
        enabled,
      });
      toast.success(creating ? `Created ${key.trim()}` : `Saved ${key.trim()}`);
      await onSaved();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save custom tool.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(v) => !v && onClose()} size="md" title={creating ? "New custom tool" : `Edit ${value.key}`}>
      <form onSubmit={submit} className="space-y-4">
        <ErrorText message={error} />
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Tool key">
            <Input value={key} onChange={(e) => setKey(e.target.value)} disabled={!creating || busy} placeholder="e.g. run_nuclei" required />
          </Field>
          <Field label="Kind">
            <Select
              value={kind}
              onChange={(e) => setKind(e.target.value as Kind)}
              disabled={busy}
              options={[
                { value: "command", label: "command (Shell template)" },
                { value: "script", label: "script (Python script)" },
                { value: "http", label: "http (HTTP request)" },
                { value: "shell", label: "shell (Bash hint only)" },
              ]}
            />
          </Field>
        </div>

        <Field label="Description">
          <Textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} disabled={busy} placeholder="What this tool does and when to call it" />
        </Field>

        {kind === "command" && (
          <Field label="Command template" help="Use {param} placeholders matching your input schema properties.">
            <Textarea rows={3} className="font-mono text-xs" value={command} onChange={(e) => setCommand(e.target.value)} disabled={busy} placeholder="nuclei -u {target} -severity {severity} -silent" required />
          </Field>
        )}

        {kind === "script" && (
          <Field label="Python code" help="Parameters are passed via TOOL_<PARAM> environment variables.">
            <Textarea rows={5} className="font-mono text-xs" value={code} onChange={(e) => setCode(e.target.value)} disabled={busy} required />
          </Field>
        )}

        {kind === "http" && (
          <div className="space-y-3">
            <div className="grid grid-cols-3 gap-2">
              <Field label="Method">
                <Select value={method} onChange={(e) => setMethod(e.target.value)} options={["GET", "POST", "PUT", "DELETE"].map((m) => ({ value: m, label: m }))} />
              </Field>
              <div className="col-span-2">
                <Field label="URL">
                  <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://..." required />
                </Field>
              </div>
            </div>
            <Field label="Headers">
              <Textarea rows={2} className="font-mono text-xs" value={headers} onChange={(e) => setHeaders(e.target.value)} placeholder="Header: value" />
            </Field>
            <Field label="Body">
              <Textarea rows={2} className="font-mono text-xs" value={body} onChange={(e) => setBody(e.target.value)} />
            </Field>
          </div>
        )}

        {kind !== "shell" && (
          <Field label="Input JSON Schema" help='Optional JSON schema, e.g. {"type":"object","properties":{"target":{"type":"string"}},"required":["target"]}'>
            <Textarea rows={4} className="font-mono text-xs" value={schema} onChange={(e) => setSchema(e.target.value)} disabled={busy} />
          </Field>
        )}

        <div className="flex items-center justify-between border-t border-border pt-3">
          <Checkbox checked={enabled} onChange={setEnabled} disabled={busy} label="Enabled" />
          <div className="flex gap-2">
            <Button onClick={onClose} disabled={busy}>Cancel</Button>
            <Button type="submit" variant="primary" loading={busy} disabled={!key.trim()}>Save tool</Button>
          </div>
        </div>
      </form>
    </Dialog>
  );
}
