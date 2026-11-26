"use client";

import type { ReactNode } from "react";
import { Bot, Brain, FilePen, MessagesSquare, RotateCcw, Target, UserCog } from "lucide-react";
import type { Schema } from "@/lib/system-types";
import { cn } from "@/lib/utils";

/** Built-in workflow order; custom agents follow. */
export const WORKFLOW = ["mainagent", "goals", "planner", "worker", "reporter", "retester"];
export const sortAgents = <T extends { key: string }>(agents: T[]) =>
  [...agents].sort((a, b) => {
    const x = WORKFLOW.indexOf(a.key), y = WORKFLOW.indexOf(b.key);
    return (x < 0 ? 99 : x) - (y < 0 ? 99 : y) || a.key.localeCompare(b.key);
  });

/** Roles that cannot be granted MCP servers or skills. */
export const NO_PROBE = ["goals", "mainagent", "reporter"];

const ICONS: Record<string, typeof Bot> = {
  mainagent: MessagesSquare, goals: Target, planner: Brain, worker: Bot, reporter: FilePen, retester: RotateCcw,
};
const PALETTE = ["#4f46e5", "#0891b2", "#059669", "#d97706", "#db2777", "#7c3aed", "#2563eb", "#65a30d", "#dc2626", "#0d9488"];

/** Stable color per agent, so the same agent reads the same everywhere. */
export function agentColor(key: string) {
  const fixed = WORKFLOW.indexOf(key);
  if (fixed >= 0) return PALETTE[fixed];
  let h = 0;
  for (const c of key) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return PALETTE[6 + (h % 4)];
}

export function AgentGlyph({ agentKey, role, size = 32 }: { agentKey: string; role: string; size?: number }) {
  const Icon = ICONS[role] ?? UserCog;
  const color = agentColor(agentKey);
  return (
    <span
      className="inline-flex shrink-0 items-center justify-center rounded-lg"
      style={{ width: size, height: size, background: `${color}14`, color }}
    >
      <Icon style={{ width: size * 0.5, height: size * 0.5 }} />
    </span>
  );
}

export function AgentDot({ agentKey, label }: { agentKey: string; label: string }) {
  return (
    <span
      title={label}
      className="inline-flex h-5 w-5 items-center justify-center rounded-full text-[9px] font-semibold uppercase text-white ring-2 ring-white"
      style={{ background: agentColor(agentKey) }}
    >
      {label.slice(0, 1)}
    </span>
  );
}

export function PageHeader({ title, description, children }: { title: string; description: string; children?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        <p className="text-sm text-muted-foreground">{description}</p>
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

export function Chip({ children, tone = "slate", className }: { children: ReactNode; tone?: "slate" | "brand" | "amber" | "emerald"; className?: string }) {
  const tones = {
    slate: "bg-slate-100 text-slate-600",
    brand: "bg-brand-subtle text-brand",
    amber: "bg-amber-50 text-amber-700",
    emerald: "bg-emerald-50 text-emerald-700",
  };
  return <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium", tones[tone], className)}>{children}</span>;
}

/** Tool input schema as a compact parameter list, raw JSON on demand. */
export function SchemaTable({ schema }: { schema: Schema }) {
  const required = new Set(schema.required ?? []);
  const rows = Object.entries(schema.properties ?? {});
  return (
    <div className="space-y-2">
      {rows.length ? (
        <div className="divide-y divide-border rounded-md border border-border">
          {rows.map(([name, p]) => (
            <div key={name} className="grid grid-cols-[minmax(120px,auto)_1fr] gap-3 px-3 py-2 text-xs">
              <div>
                <code className="font-mono font-medium">{name}</code>
                {required.has(name) && <span className="ml-1 text-danger">*</span>}
                <div className="text-[11px] text-muted-foreground">
                  {p.type ?? p.anyOf?.map((x) => x.type ?? "null").join(" | ") ?? (p.$ref ? "reference" : "value")}
                </div>
              </div>
              <p className="text-muted-foreground">{p.description || "—"}</p>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">This tool takes no parameters.</p>
      )}
      <details>
        <summary className="cursor-pointer text-xs text-muted-foreground">JSON schema</summary>
        <pre className="mt-1 max-h-64 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px]">{JSON.stringify(schema, null, 2)}</pre>
      </details>
    </div>
  );
}
