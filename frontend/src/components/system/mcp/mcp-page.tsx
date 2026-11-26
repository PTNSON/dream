"use client";

import { useState } from "react";
import { Pencil, Plug, Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button, Card, Confirm, Empty, Input } from "@/components/ui";
import { systemRequest } from "@/lib/system-client";
import type { MCPServer } from "@/lib/system-types";
import { cn } from "@/lib/utils";
import { useSystem, useUsageStats } from "../system-context";
import { agentLabel } from "../agent-utils";
import { Chip, PageHeader, agentColor, sortAgents } from "../shared";
import { ServerDialog, blankServer } from "./server-dialog";

const endpoint = (s: MCPServer) => (s.transport === "stdio" ? [s.command, ...s.args].join(" ") : s.url);

export function MCPPage() {
  const { data, loading, reload } = useSystem();
  const { stats, reload: reloadStats } = useUsageStats();
  const { mcp, agents } = data!;
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<{ server: MCPServer; creating: boolean } | null>(null);
  const [deleting, setDeleting] = useState<MCPServer | null>(null);
  const [busy, setBusy] = useState(false);

  const users = (key: string) => sortAgents(agents.filter((a) => a.mcp_keys.includes(key)));
  const servers = mcp.filter((s) => `${s.name} ${s.key} ${endpoint(s)}`.toLowerCase().includes(query.trim().toLowerCase()));
  const calls = (key: string) => (stats?.tools ?? []).filter((u) => u.name.startsWith(`mcp__${key}__`)).reduce((n, u) => n + u.calls, 0);
  const totalTools = mcp.reduce((n, s) => n + s.tools.length, 0);

  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await systemRequest(`mcp/${deleting.key}`, { method: "DELETE" });
      toast.success("MCP server removed");
      setDeleting(null);
      await reload();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[1400px] space-y-5 px-6 py-6">
        <PageHeader title="MCP" description="External tool servers and the agents that use them.">
          <Button
            size="md"
            onClick={() => {
              void reload();
              void reloadStats();
            }}
            disabled={loading}
          >
            <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} /> Refresh
          </Button>
          <Button size="md" variant="primary" onClick={() => setEditing({ server: { ...blankServer }, creating: true })}>
            <Plus className="h-4 w-4" /> Add server
          </Button>
        </PageHeader>

        <div className="flex flex-wrap items-center gap-3">
          <div className="relative w-full max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input aria-label="Search MCP servers" className="pl-9" placeholder="Search servers" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
          <span className="text-xs text-muted-foreground">
            {mcp.length} servers · {mcp.filter((s) => s.enabled).length} enabled · {totalTools} tools discovered
          </span>
        </div>

        {servers.length ? (
          <Card className="overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/50">
                    <th className="px-4 py-3 text-left text-xs font-medium text-muted-foreground">Server</th>
                    <th className="px-3 py-3 text-right text-xs font-medium text-muted-foreground">Tools</th>
                    <th className="px-3 py-3 text-right text-xs font-medium text-muted-foreground">Calls</th>
                    <th className="px-3 py-3 text-left text-xs font-medium text-muted-foreground">Used by</th>
                    <th className="w-20 px-3" />
                  </tr>
                </thead>
                <tbody>
                  {servers.map((s) => (
                    <tr key={s.key} className={cn("group border-b border-border/70 last:border-0 hover:bg-muted/30", !s.enabled && "opacity-60")}>
                      <td className="max-w-[420px] px-4 py-3">
                        <button className="flex w-full items-start gap-3 text-left" onClick={() => setEditing({ server: s, creating: false })}>
                          <span className="mt-0.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
                            <Plug className="h-4 w-4" />
                          </span>
                          <span className="min-w-0">
                            <span className="flex items-center gap-2">
                              <span className={cn("h-1.5 w-1.5 rounded-full", s.enabled ? "bg-emerald-500" : "bg-slate-300")} title={s.enabled ? "Enabled" : "Disabled"} />
                              <span className="font-medium group-hover:text-brand">{s.name}</span>
                              <Chip>{s.transport.toUpperCase()}</Chip>
                            </span>
                            <span className="block truncate font-mono text-[11px] text-muted-foreground" title={endpoint(s)}>
                              {endpoint(s) || "—"}
                            </span>
                          </span>
                        </button>
                      </td>
                      <td className="px-3 py-3 text-right font-mono text-xs">{s.tools.length || <span className="text-muted-foreground">—</span>}</td>
                      <td className="px-3 py-3 text-right font-mono text-xs">{calls(s.key)}</td>
                      <td className="px-3 py-3">
                        <div className="flex flex-wrap gap-1">
                          {users(s.key).length ? (
                            users(s.key).map((a) => (
                              <span
                                key={a.key}
                                className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
                                style={{ background: `${agentColor(a.key)}14`, color: agentColor(a.key) }}
                              >
                                <span className="h-1.5 w-1.5 rounded-full" style={{ background: agentColor(a.key) }} />
                                {agentLabel(a)}
                              </span>
                            ))
                          ) : (
                            <span className="text-[11px] text-muted-foreground">Not used</span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex justify-end gap-0.5 opacity-0 transition-opacity group-hover:opacity-100">
                          <Button size="icon" variant="ghost" aria-label={`Edit ${s.name}`} onClick={() => setEditing({ server: s, creating: false })}>
                            <Pencil className="h-3.5 w-3.5" />
                          </Button>
                          <Button size="icon" variant="ghost" aria-label={`Delete ${s.name}`} onClick={() => setDeleting(s)}>
                            <Trash2 className="h-3.5 w-3.5 text-danger" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ) : (
          <Card>
            <Empty title={query ? "No matching servers" : "No MCP servers configured"}>Add a server to extend the tools available to agents.</Empty>
          </Card>
        )}
      </div>

      {editing && (
        <ServerDialog
          key={editing.creating ? "new" : editing.server.key}
          value={editing.server}
          creating={editing.creating}
          existingKeys={mcp.map((s) => s.key)}
          callsFor={(tool) => stats?.tools.find((u) => u.name === `mcp__${editing.server.key}__${tool}`)?.calls ?? 0}
          onClose={() => setEditing(null)}
        />
      )}
      <Confirm
        open={Boolean(deleting)}
        onOpenChange={(v) => !v && setDeleting(null)}
        title={`Remove ${deleting?.name ?? "server"}?`}
        description="The server will be unassigned from every agent. Installed software and existing task history are preserved."
        confirmLabel="Remove server"
        pending={busy}
        onConfirm={() => void remove()}
      />
    </div>
  );
}
