"use client";

import { useState } from "react";
import Link from "next/link";
import { BookOpen, ChevronRight, Search } from "lucide-react";
import { Card, Empty, ErrorText, Input } from "@/components/ui";
import { useSystem, useUsageStats } from "../system-context";
import { agentLabel } from "../agent-utils";
import { PageHeader, agentColor, sortAgents } from "../shared";

export function SkillsPage() {
  const { data } = useSystem();
  const { stats, error: statsError } = useUsageStats();
  const { skills, agents } = data!;
  const [query, setQuery] = useState("");

  const usage = new Map(stats?.skills.map((s) => [s.skill_name, s]));
  const used = skills.filter((s) => usage.has(s.name));
  const totalCalls = used.reduce((n, s) => n + (usage.get(s.name)?.calls ?? 0), 0);
  const maxCalls = Math.max(1, ...skills.map((s) => usage.get(s.name)?.calls ?? 0));
  const filter = query.trim().toLowerCase();
  const rows = skills
    .filter((s) => `${s.name} ${s.description}`.toLowerCase().includes(filter))
    .sort((a, b) => (usage.get(b.name)?.calls ?? 0) - (usage.get(a.name)?.calls ?? 0) || a.name.localeCompare(b.name));
  const holders = (name: string) => sortAgents(agents.filter((a) => a.skills.includes(name)));

  const metrics = [
    { label: "Skills installed", value: skills.length, hint: stats ? `${used.length} called at least once` : undefined },
    { label: "Total calls", value: stats ? totalCalls : "—" },
    { label: "Never used", value: stats ? skills.length - used.length : "—", hint: "not yet loaded by an agent" },
  ];

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[1200px] space-y-5 px-6 py-6">
        <PageHeader title="Skills" description="Reusable instruction packages that agents can load on demand." />

        <div className="grid grid-cols-3 gap-3">
          {metrics.map((m) => (
            <Card key={m.label} className="p-4">
              <div className="text-2xl font-semibold tabular-nums">{m.value}</div>
              <div className="text-xs font-medium text-muted-foreground">{m.label}</div>
              {m.hint && <div className="mt-0.5 text-[11px] text-muted-foreground/80">{m.hint}</div>}
            </Card>
          ))}
        </div>
        <ErrorText message={statsError} />


        <Card className="overflow-hidden">
          <div className="flex items-center gap-3 border-b border-border p-3">
            <div className="relative w-full max-w-xs">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
              <Input aria-label="Search skills" className="pl-9" placeholder="Search skills" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
            <span className="text-xs text-muted-foreground">Sorted by usage</span>
          </div>
          {rows.length ? (
            <ul className="divide-y divide-border">
              {rows.map((s) => {
                const u = usage.get(s.name);
                const who = holders(s.name);
                return (
                  <li key={s.name}>
                    <Link href={`/system/skills/${encodeURIComponent(s.name)}`} className="group grid grid-cols-[auto_1fr_180px_minmax(110px,240px)_auto] items-center gap-4 px-4 py-3 hover:bg-muted/40">
                      <span className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-violet-50 text-violet-600">
                        <BookOpen className="h-4 w-4" />
                      </span>
                      <span className="min-w-0">
                        <code className="block truncate text-sm font-medium group-hover:text-brand">{s.name}</code>
                        <span className="block truncate text-xs text-muted-foreground">{s.description || "No description"}</span>
                      </span>
                      <span className="flex items-center gap-2">
                        <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                          <span className="block h-full rounded-full bg-violet-500" style={{ width: `${((u?.calls ?? 0) / maxCalls) * 100}%` }} />
                        </span>
                        <span className="w-14 text-right font-mono text-xs tabular-nums">{u?.calls ?? 0}</span>
                      </span>
                      <span className="flex flex-wrap items-center gap-1" title={who.map((a) => agentLabel(a)).join(", ") || "No agent can use it"}>
                        {who.length ? (
                          who.map((a) => (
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
                          <span className="text-[11px] text-muted-foreground">No agents</span>
                        )}
                      </span>
                      <ChevronRight className="h-4 w-4 text-muted-foreground/60" />
                    </Link>
                  </li>
                );
              })}
            </ul>
          ) : (
            <Empty title={filter ? "No matching skills" : "No skills installed"} />
          )}
        </Card>
      </div>
    </div>
  );
}
