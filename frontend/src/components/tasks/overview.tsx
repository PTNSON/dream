"use client";

import { useState } from "react";
import { Activity, Bug, CalendarPlus, Clock, Coins, Cpu, Flag, ListChecks, Play, Target, TriangleAlert } from "lucide-react";
import { Card, ErrorText, Metric, Pager, Progress, Section, StatusPill } from "@/components/ui";
import { useTaskResource } from "@/lib/task-client";
import { compactNumber, dateTime, runtime, taskNodeTitle, type Node, type PageInfo, type Task } from "@/lib/task-types";

type IntentNode = { id: string; state: string; label: string; blocked_reason?: string | null };

export function TaskOverview({ task }: { task: Task }) {
  const id = String(task.id);
  const summary = useTaskResource<Task>(`/${id}/summary`);
  const [cursors, setCursors] = useState(["0"]);
  const goals = useTaskResource<PageInfo & { nodes: Node[] }>(`/${id}/nodes?kind=goal&limit=100&after_id=${cursors.at(-1)}`);
  const intents = useTaskResource<{ nodes: IntentNode[] }>(`/${id}/graph?kind=intent&node_limit=500&edge_limit=1`);

  const intentRows = intents.data?.nodes ?? [];
  const running = intentRows.filter((i) => i.state === "running");
  const open = intentRows.filter((i) => i.state === "open");
  const blocked = intentRows.filter((i) => i.state === "blocked");
  const goalsTotal = summary.data?.goals_total ?? task.goals_total ?? 0;
  const goalsMet = summary.data?.goals_met ?? task.goals_met ?? 0;
  const usage = summary.data?.usage ?? task.usage ?? null;

  // Task timeline, shown as one slim strip instead of a full card.
  const times = [
    { icon: CalendarPlus, label: "Created", value: task.created_at },
    { icon: Play, label: "Started", value: task.started_at },
    { icon: Flag, label: "Ended", value: task.ended_at },
    { icon: Activity, label: "Last activity", value: summary.data?.recent_activity },
    ...(task.deadline_at ? [{ icon: Clock, label: "Deadline", value: task.deadline_at }] : []),
  ];

  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-1.5 rounded-lg border border-border bg-card px-4 py-2 text-xs">
        {times.map(({ icon: Icon, label, value }) => (
          <span key={label} className="inline-flex items-center gap-1.5">
            <Icon className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="text-muted-foreground">{label}</span>
            <span className="font-medium tabular-nums">{dateTime(value)}</span>
          </span>
        ))}
        {task.control_reason && <span className="text-muted-foreground">Control reason: {task.control_reason}</span>}
      </div>
      <ErrorText message={summary.error ?? task.error ?? null} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        <Metric label="Goals met" icon={<ListChecks className="h-4 w-4" />} value={`${goalsMet}/${goalsTotal}`} hint={<Progress value={goalsMet} max={goalsTotal || 1} className="mt-1" />} />
        <Metric label="Findings" icon={<Bug className="h-4 w-4" />} value={summary.data?.findings ?? 0} hint="confirmed" />
        <Metric label="Workers" icon={<Cpu className="h-4 w-4" />} value={summary.data?.running_workers ?? task.running_workers ?? 0} hint={`active${task.workers ? ` / ${task.workers} slots` : ""}`} />
        <Metric label="Intents" icon={<Target className="h-4 w-4" />} value={running.length} hint={`running · ${open.length} open · ${blocked.length} blocked`} />
        <Metric label="Runtime" icon={<Clock className="h-4 w-4" />} value={runtime(task.started_at, task.ended_at)} hint={`${compactNumber(summary.data?.tool_calls ?? 0)} tool calls`} />
      </div>

      <Section title="Tokens" icon={<Coins className="h-4 w-4" />} extra={usage ? `${usage.measured_calls} measured calls` : undefined}>
        {usage ? (
          <div className="grid grid-cols-2 gap-2 text-center sm:grid-cols-4">
            {(
              [
                ["Input", compactNumber(usage.input_tokens)],
                ["Output", compactNumber(usage.output_tokens)],
                ["Cache read", compactNumber(usage.cache_read_tokens)],
                ["Cache hit", usage.input_tokens > 0 ? `${Math.round((usage.cache_read_tokens / usage.input_tokens) * 100)}%` : "—"],
              ] as const
            ).map(([label, value]) => (
              <div key={label} className="rounded-md bg-muted px-2 py-2">
                <div className="text-base font-semibold tabular-nums">{value}</div>
                <div className="text-[11px] text-muted-foreground">{label}</div>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">No token usage recorded yet.</p>
        )}
      </Section>

      <Section title="Objective" icon={<Target className="h-4 w-4" />}>
        <div className="grid gap-x-8 gap-y-4 md:grid-cols-2">
          <div>
            <p className="mb-1 text-xs font-medium text-muted-foreground">Instructions</p>
            <p className="whitespace-pre-wrap break-words text-sm">{task.description?.trim() || "—"}</p>
          </div>
          <div>
            <p className="mb-1 text-xs font-medium text-muted-foreground">Goal</p>
            <p className="whitespace-pre-wrap break-words text-sm">{task.goal?.trim() || "—"}</p>
          </div>
          {Boolean(task.source_task_ids?.length) && (
            <div className="md:col-span-2">
              <p className="mb-1 text-xs font-medium text-muted-foreground">Reference tasks</p>
              <p className="text-sm">{task.source_task_ids?.map((s) => `#${s}`).join(", ")}</p>
            </div>
          )}
        </div>
      </Section>

      <Section title="Goals" icon={<ListChecks className="h-4 w-4" />} extra={`${goalsMet}/${goalsTotal} met`} bodyClassName="p-0">
        <div className="p-4">
          <ErrorText message={goals.error} />
          {goals.data?.nodes.length ? (
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {goals.data.nodes.map((node) => (
                <div
                  key={node.id}
                  className={`flex flex-col gap-2 rounded-md border px-3 py-2.5 text-sm ${node.state === "met" ? "border-emerald-200 bg-emerald-50/50" : "border-border"}`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <StatusPill value={node.state} />
                    <span className="font-mono text-[11px] text-muted-foreground">#{node.id}</span>
                  </div>
                  <span className="break-words">{taskNodeTitle(node)}</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              {goals.error ? "Goals unavailable." : !goals.data ? "Loading goals…" : "Goals appear here after the agent creates its plan."}
            </p>
          )}
        </div>
        <Pager
          more={goals.data?.has_more ?? false}
          loading={goals.loading}
          canPrevious={cursors.length > 1}
          onPrevious={() => setCursors((c) => c.slice(0, -1))}
          onNext={() => goals.data?.next_after_id && setCursors((c) => [...c, goals.data!.next_after_id!])}
        />
      </Section>

      {blocked.length > 0 && (
        <Card className="border-red-200">
          <div className="flex items-center gap-2 border-b border-red-100 px-4 py-2.5">
            <TriangleAlert className="h-4 w-4 text-danger" />
            <h2 className="text-sm font-semibold">Blocked intents</h2>
            <span className="text-xs text-muted-foreground">{blocked.length} waiting</span>
          </div>
          <div className="space-y-1.5 p-4">
            {blocked.slice(0, 20).map((i) => (
              <div key={i.id} className="flex items-center gap-2 text-sm">
                <StatusPill value={i.state} />
                <span className="min-w-0 flex-1 truncate" title={i.label}>
                  {i.label}
                </span>
                {i.blocked_reason && (
                  <span className="max-w-[220px] shrink-0 truncate text-xs text-muted-foreground" title={i.blocked_reason}>
                    {i.blocked_reason}
                  </span>
                )}
              </div>
            ))}
            {blocked.length > 20 && <p className="text-xs text-muted-foreground">…and {blocked.length - 20} more</p>}
          </div>
        </Card>
      )}
    </div>
  );
}
