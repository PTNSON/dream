"use client";

import * as React from "react";
import { getDashboard } from "@/lib/api";
import type { Dashboard, TaskSummary } from "@/lib/types";
import { StatCards } from "@/components/stat-cards";
import { FindingsPanel } from "@/components/findings-panel";
import { CoveragePanel } from "@/components/coverage-panel";
import { TaskSelector } from "@/components/task-selector";
import { Badge } from "@/components/ui/badge";

const STATUS_TONES: Record<string, string> = {
  achieved: "bg-emerald-500/15 text-emerald-400",
  running: "bg-sky-500/15 text-sky-400",
  open: "bg-sky-500/15 text-sky-400",
  timeout: "bg-amber-500/15 text-amber-400",
  stalled: "bg-amber-500/15 text-amber-400",
  failed: "bg-rose-500/15 text-rose-400",
};

function StatusBadge({ status }: { status: string }) {
  const tone = STATUS_TONES[status] ?? "bg-slate-500/15 text-slate-300";
  return (
    <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${tone}`}>{status}</span>
  );
}

export function DashboardView({
  tasks,
  initialData,
  initialTaskId,
}: {
  tasks: TaskSummary[];
  initialData: Dashboard;
  initialTaskId: number;
}) {
  const [data, setData] = React.useState(initialData);
  const [taskId, setTaskId] = React.useState(initialTaskId);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function select(id: number) {
    if (id === taskId || loading) return;
    setTaskId(id);
    setLoading(true);
    setError(null);
    try {
      const next = await getDashboard(id);
      setData(next);
      try {
        window.history.replaceState(null, "", `/?task=${id}`);
      } catch {
        /* ignore */
      }
    } catch {
      // keep the current data; surface a small inline error
      setTaskId(data.task.id);
      setError("Không tải được task này (API lỗi hoặc đã tắt).");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="mx-auto w-full max-w-7xl px-4 py-6 md:px-6 lg:py-8">
      {/* Header — no account / theme controls by design */}
      <header className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-lg font-semibold">Dream</h1>
            <Badge variant="secondary">Task #{data.task.id}</Badge>
            <StatusBadge status={data.task.status} />
          </div>
          <p className="mt-1 max-w-3xl truncate text-sm text-muted-foreground">{data.task.goal}</p>
          {error ? <p className="mt-1 text-xs text-rose-400">{error}</p> : null}
        </div>
        <TaskSelector tasks={tasks} current={taskId} onChange={select} disabled={loading} />
      </header>

      <div
        className={
          loading ? "pointer-events-none opacity-50 transition-opacity" : "transition-opacity"
        }
      >
        <section className="mb-4">
          <StatCards stats={data.stats} rounds={data.task.rounds} />
        </section>

        <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <FindingsPanel findings={data.findings} />
          </div>
          <div className="lg:col-span-1">
            <CoveragePanel stats={data.stats} />
          </div>
        </section>
      </div>
    </main>
  );
}
