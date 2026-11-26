"use client";

import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { Button, Switch } from "@/components/ui";
import { putSystem } from "@/lib/system-client";
import type { AgentSummary } from "@/lib/system-types";
import { cn } from "@/lib/utils";
import { useSystem } from "../system-context";
import { agentLabel, configBody } from "../agent-utils";
import { AgentGlyph, WORKFLOW, agentColor, sortAgents } from "../shared";
import { AgentDetailPanel } from "./agent-detail";

export function AgentsPage() {
  const { data, loading, reload } = useSystem();
  const { agents, profiles } = data!;
  const [selected, setSelected] = useState<string | null>(null);
  const [toggling, setToggling] = useState<string | null>(null);

  const sorted = sortAgents(agents);
  useEffect(() => {
    if (!selected || !agents.some((a) => a.key === selected)) setSelected(sorted[0]?.key ?? null);
  }, [agents, selected, sorted]);

  const builtin = sorted.filter((a) => a.builtin);
  const custom = sorted.filter((a) => !a.builtin);
  const model = (a: AgentSummary) => (a.profile_key ? (profiles.find((p) => p.key === a.profile_key)?.name ?? a.profile_key) : "Default model");

  async function toggle(a: AgentSummary, enabled: boolean) {
    setToggling(a.key);
    try {
      await putSystem(`agents/${a.key}/config`, { ...configBody(a), enabled });
      toast.success(`${agentLabel(a)} ${enabled ? "enabled" : "disabled"}`);
      await reload();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setToggling(null);
    }
  }

  const row = (a: AgentSummary, workflow: boolean) => (
    <li key={a.key} className="relative">
      {workflow && <span aria-hidden className="absolute left-[27px] top-0 h-full w-px bg-border" />}
      <div
        role="button"
        tabIndex={0}
        onClick={() => setSelected(a.key)}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setSelected(a.key)}
        className={cn(
          "relative flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 transition-colors",
          selected === a.key ? "bg-card shadow-[0_1px_3px_rgba(16,24,40,0.08)] ring-1 ring-border" : "hover:bg-card/70",
          !a.enabled && "opacity-60",
        )}
      >
        <span className="relative z-10 rounded-lg bg-background">
          <AgentGlyph agentKey={a.key} role={a.role} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-sm font-medium">{agentLabel(a)}</span>
            {selected === a.key && <span className="h-1.5 w-1.5 rounded-full" style={{ background: agentColor(a.key) }} />}
          </div>
          <div className="truncate text-[11px] text-muted-foreground">
            {model(a)} · {a.tools.length} tools{a.mcp_keys.length ? ` · ${a.mcp_keys.length} MCP` : ""}
            {a.skills.length ? ` · ${a.skills.length} skills` : ""}
          </div>
        </div>
        <Switch size="sm" checked={a.enabled} disabled={toggling === a.key} label={`Enable ${agentLabel(a)}`} onChange={(v) => void toggle(a, v)} />
      </div>
    </li>
  );

  return (
    <div className="flex min-h-0 flex-1">
      <aside className="flex w-80 shrink-0 flex-col border-r border-border bg-muted/40">
        <div className="space-y-3 border-b border-border px-4 pb-3 pt-5">
          <div className="flex items-center justify-between">
            <h1 className="text-lg font-semibold tracking-tight">Agents</h1>
            <Button size="icon" variant="ghost" aria-label="Refresh" onClick={() => void reload()} disabled={loading}>
              <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
            </Button>
          </div>
        </div>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3">
          {builtin.length > 0 && (
            <section>
              <p className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Workflow</p>
              <ul className="[&>li:first-child>span]:top-1/2 [&>li:last-child>span]:h-1/2">
                {builtin.map((a) => row(a, WORKFLOW.includes(a.key) && builtin.length > 1))}
              </ul>
            </section>
          )}
          {custom.length > 0 && (
            <section>
              <p className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Custom specialists</p>
              <ul>{custom.map((a) => row(a, false))}</ul>
            </section>
          )}
          {!builtin.length && !custom.length && <p className="px-3 py-6 text-center text-sm text-muted-foreground">No agents.</p>}
        </div>
      </aside>

      <main className="min-w-0 flex-1 overflow-hidden">
        {selected ? <AgentDetailPanel key={selected} agentKey={selected} onDeleted={() => setSelected(null)} /> : null}
      </main>

    </div>
  );
}
