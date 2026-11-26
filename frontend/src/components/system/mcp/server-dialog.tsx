"use client";

import { useState, type FormEvent } from "react";
import { ChevronRight, RefreshCw, Wrench } from "lucide-react";
import { toast } from "sonner";
import { Button, Checkbox, Dialog, Empty, ErrorText, Field, Input, Notice, Textarea } from "@/components/ui";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { MCPServer, MCPTool } from "@/lib/system-types";
import { cn } from "@/lib/utils";
import { useSystem } from "../system-context";
import { agentLabel } from "../agent-utils";
import { AgentDot, SchemaTable } from "../shared";

export const blankServer: MCPServer = {
  key: "", name: "", transport: "stdio", command: "", args: [], url: "", env_refs: {}, header_refs: {}, enabled: true, timeout_seconds: 90, tools: [],
};

/** "NAME=BACKEND_ENV_VAR" lines → object; values must be env var names, never secrets. */
function pairs(text: string) {
  const out: Record<string, string> = {};
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const i = line.indexOf("=");
    if (i < 1 || !/^[A-Z_][A-Z0-9_]*$/.test(line.slice(i + 1).trim())) throw new Error("Use NAME=BACKEND_ENV_VAR on each credential-reference line.");
    out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}
const pairText = (v: Record<string, string>) => Object.entries(v).map(([k, x]) => `${k}=${x}`).join("\n");

const TRANSPORTS: { value: MCPServer["transport"]; label: string; hint: string }[] = [
  { value: "stdio", label: "stdio", hint: "Local process" },
  { value: "http", label: "HTTP", hint: "Streamable HTTP" },
  { value: "sse", label: "SSE", hint: "Server-sent events" },
];

export function ServerDialog({
  value, creating, existingKeys, callsFor, onClose,
}: {
  value: MCPServer;
  creating: boolean;
  existingKeys: string[];
  callsFor: (tool: string) => number;
  onClose: () => void;
}) {
  const { data, reload } = useSystem();
  const [tab, setTab] = useState<"config" | "tools">("config");
  const [form, setForm] = useState(value);
  const [args, setArgs] = useState(value.args.join("\n"));
  const [env, setEnv] = useState(pairText(value.env_refs));
  const [headers, setHeaders] = useState(pairText(value.header_refs));
  const [tools, setTools] = useState<MCPTool[]>(value.tools);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = <K extends keyof MCPServer>(k: K, v: MCPServer[K]) => setForm((f) => ({ ...f, [k]: v }));
  const assigned = data!.agents.filter((a) => a.mcp_keys.includes(value.key));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (creating && existingKeys.includes(form.key)) throw new Error("This server key already exists. Choose another key.");
      const { tools: _ignored, ...body } = form;
      void _ignored;
      await putSystem("mcp", {
        ...body,
        args: args.split("\n").map((v) => v.trim()).filter(Boolean),
        env_refs: pairs(env),
        header_refs: pairs(headers),
      });
      toast.success(creating ? "MCP server added" : "MCP server saved");
      await reload();
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function discover() {
    setError(null);
    setBusy(true);
    try {
      const next = await systemRequest<MCPTool[]>(`mcp/${value.key}/discover`, { method: "POST" });
      setTools(next);
      setOpen(null);
      toast.success(`${next.length} tools discovered`);
      await reload();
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
      title={creating ? "Add MCP server" : value.name}
      description={creating ? "Connect an external tool server." : `${value.key} · ${value.transport.toUpperCase()}`}
    >
      <div className="flex h-full flex-col gap-4">
        {!creating && (
          <div className="flex items-center justify-between gap-3">
            <div className="inline-flex rounded-md bg-slate-100 p-0.5 text-sm" role="tablist">
              {(["config", "tools"] as const).map((t) => (
                <button
                  key={t}
                  role="tab"
                  aria-selected={tab === t}
                  onClick={() => setTab(t)}
                  className={cn("rounded px-3 py-1 font-medium", tab === t ? "bg-card shadow-sm" : "text-muted-foreground")}
                >
                  {t === "config" ? "Configuration" : `Tools · ${tools.length}`}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              {assigned.length ? (
                <>
                  Used by
                  <span className="flex -space-x-1">
                    {assigned.map((a) => (
                      <AgentDot key={a.key} agentKey={a.key} label={agentLabel(a)} />
                    ))}
                  </span>
                </>
              ) : (
                "Not granted to any agent"
              )}
            </div>
          </div>
        )}
        <ErrorText message={error} />

        {tab === "config" ? (
          <form onSubmit={(e) => void submit(e)} className="space-y-5">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Server name">
                <Input required maxLength={120} value={form.name} placeholder="Browser" onChange={(e) => set("name", e.target.value)} />
              </Field>
              <Field label="Server key" help="Used in tool names; cannot be changed later.">
                <Input
                  required
                  pattern={"[a-z][a-z0-9_\\-]{0,63}"}
                  maxLength={64}
                  className="font-mono"
                  value={form.key}
                  disabled={!creating}
                  placeholder="browser"
                  onChange={(e) => set("key", e.target.value)}
                />
              </Field>
            </div>
            <Field label="Transport">
              <div className="grid grid-cols-3 gap-2">
                {TRANSPORTS.map((t) => (
                  <button
                    key={t.value}
                    type="button"
                    onClick={() => set("transport", t.value)}
                    className={cn(
                      "rounded-lg border px-3 py-2 text-left transition-colors",
                      form.transport === t.value ? "border-brand bg-brand-subtle/50 ring-1 ring-brand" : "border-border hover:bg-muted/50",
                    )}
                  >
                    <div className="text-sm font-medium">{t.label}</div>
                    <div className="text-xs text-muted-foreground">{t.hint}</div>
                  </button>
                ))}
              </div>
            </Field>
            {form.transport === "stdio" ? (
              <>
                <Field label="Command" help="Executable inside the backend container. Put arguments below.">
                  <Input required className="font-mono" maxLength={1000} spellCheck={false} value={form.command} placeholder="playwright-mcp" onChange={(e) => set("command", e.target.value)} />
                </Field>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Arguments" help="One per line, no shell quoting.">
                    <Textarea rows={4} className="font-mono text-xs" spellCheck={false} value={args} placeholder={"--headless\n--no-sandbox"} onChange={(e) => setArgs(e.target.value)} />
                  </Field>
                  <Field label="Environment references" help="VAR=BACKEND_ENV_VAR — names only, never secrets.">
                    <Textarea rows={4} className="font-mono text-xs" spellCheck={false} value={env} placeholder="TOKEN=MCP_TOKEN" onChange={(e) => setEnv(e.target.value)} />
                  </Field>
                </div>
              </>
            ) : (
              <>
                <Field label="Server URL">
                  <Input type="url" required className="font-mono" value={form.url} placeholder="http://mcp-server:8000/mcp" onChange={(e) => set("url", e.target.value)} />
                </Field>
                <Field label="Header references" help="Header=BACKEND_ENV_VAR — names only, never secrets.">
                  <Textarea rows={3} className="font-mono text-xs" spellCheck={false} value={headers} placeholder="Authorization=MCP_AUTH_HEADER" onChange={(e) => setHeaders(e.target.value)} />
                </Field>
              </>
            )}
            <div className="flex flex-wrap items-end gap-6">
              <div className="w-40">
                <Field label="Timeout (seconds)">
                  <Input type="number" min={1} max={300} required value={form.timeout_seconds} onChange={(e) => set("timeout_seconds", Number(e.target.value))} />
                </Field>
              </div>
              <Checkbox className="pb-2" checked={form.enabled} onChange={(v) => set("enabled", v)} label="Enabled — only enabled servers can be granted and connected" />
            </div>
            <div className="flex justify-end gap-2 border-t border-border pt-4">
              <Button disabled={busy} onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" loading={busy}>
                {creating ? "Add server" : "Save server"}
              </Button>
            </div>
          </form>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-3">
              <p className="text-xs text-muted-foreground">Tools exposed by the saved configuration.</p>
              <Button onClick={() => void discover()} loading={busy} disabled={!value.enabled}>
                {!busy && <RefreshCw className="h-3.5 w-3.5" />} Discover tools
              </Button>
            </div>
            {!value.enabled && <Notice>Enable and save the server before discovering tools.</Notice>}
            {tools.length ? (
              <ul className="divide-y divide-border rounded-lg border border-border">
                {tools.map((t) => (
                  <li key={t.name}>
                    <button className="flex w-full items-start gap-2 px-3 py-2.5 text-left hover:bg-muted/40" onClick={() => setOpen(open === t.name ? null : t.name)}>
                      <ChevronRight className={cn("mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform", open === t.name && "rotate-90")} />
                      <Wrench className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-600" />
                      <span className="min-w-0 flex-1">
                        <code className="text-[13px] font-medium">{t.name}</code>
                        {t.description && <span className="block line-clamp-2 text-xs text-muted-foreground">{t.description}</span>}
                      </span>
                      <span className="shrink-0 font-mono text-[11px] text-muted-foreground">{callsFor(t.name)} calls</span>
                    </button>
                    {open === t.name && (
                      <div className="px-10 pb-3">
                        <SchemaTable schema={t.inputSchema} />
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <Empty title="No tool catalog yet">Discover tools to check the connection and load their schemas.</Empty>
            )}
          </div>
        )}
      </div>
    </Dialog>
  );
}
