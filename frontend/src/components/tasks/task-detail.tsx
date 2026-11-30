"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { ArrowLeft, Clock, Coins, RefreshCw } from "lucide-react";
import { Button, Empty, ErrorText, Notice, StatusPill } from "@/components/ui";
import { useTaskResource } from "@/lib/task-client";
import { compactNumber, dateTime, runtime, taskState, type Task } from "@/lib/task-types";
import { cn } from "@/lib/utils";
import { TaskActions } from "./task-actions";
import { SessionWorkspace } from "./session/session-workspace";
import { TaskOverview } from "./overview";
import { TaskFindings } from "./findings";
import { TaskReport } from "./report";

// Graph libraries are heavy and browser-only; load them on demand.
const ExplorationGraph = dynamic(() => import("./exploration-graph").then((m) => m.ExplorationGraph), {
  ssr: false,
  loading: () => <Empty title="Loading graph workspace…" />,
});

type Tab = { value: string; label: string; fill?: boolean; render: (id: string, task: Task) => ReactNode };
const TABS: Tab[] = [
  { value: "sessions", label: "Session", fill: true, render: (id, task) => <SessionWorkspace id={id} task={task} /> },
  { value: "overview", label: "Overview", render: (_, task) => <TaskOverview task={task} /> },
  { value: "findings", label: "Findings", render: (id) => <TaskFindings id={id} /> },
  { value: "graph", label: "Exploitation Graph", fill: true, render: (id) => <ExplorationGraph id={id} /> },
  { value: "report", label: "Report", render: (id) => <TaskReport id={id} /> },
];

export function TaskDetail({ id }: { id: string }) {
  const resource = useTaskResource<Task>(`/${id}/execution`);
  // Token totals come from /summary (the execution endpoint has no usage); refreshed less often.
  const usage = useTaskResource<Task>(`/${id}/summary`, 15000).data?.usage;
  const task = resource.data;
  const [tab, setTab] = useState("sessions");

  // Keep the selected tab in ?tab= so reloads and shared links land on the same view.
  useEffect(() => {
    const read = () => {
      const value = new URLSearchParams(window.location.search).get("tab");
      setTab(value && TABS.some((t) => t.value === value) ? value : "sessions");
    };
    read();
    window.addEventListener("popstate", read);
    return () => window.removeEventListener("popstate", read);
  }, []);
  function select(value: string) {
    setTab(value);
    const url = new URL(window.location.href);
    if (value === "sessions") url.searchParams.delete("tab");
    else url.searchParams.set("tab", value);
    window.history.replaceState(window.history.state, "", url);
  }
  const current = TABS.find((t) => t.value === tab) ?? TABS[0];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="shrink-0 border-b border-border bg-card px-5 pt-3">
        <div className="flex flex-wrap items-center gap-2">
          <Link href="/tasks" aria-label="All tasks" title="All tasks" className="inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground hover:bg-accent">
            <ArrowLeft className="h-4 w-4" />
          </Link>
          <h1 className="min-w-0 flex-1 truncate text-base font-semibold" title={task?.goal}>
            {task?.goal ?? `Task #${id}`}
          </h1>
          <code className="rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">#{id}</code>
          {task && <StatusPill value={taskState(task)} />}
          <Button size="icon" variant="ghost" aria-label="Refresh task" disabled={resource.loading} onClick={resource.reload}>
            <RefreshCw className={cn("h-4 w-4", resource.loading && "animate-spin")} />
          </Button>
          {task && <TaskActions task={task} onUpdate={resource.reload} disabled={Boolean(resource.error)} />}
        </div>
        <div className="ml-10 mt-0.5 flex items-center gap-4">
          <p className="min-w-0 flex-1 truncate text-xs text-muted-foreground" title={task?.description}>
            {task?.description}
          </p>
          {task && (
            <div className="flex shrink-0 flex-col items-end gap-0.5">
              <span
                className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
                title={task.started_at ? `Started ${dateTime(task.started_at)}${task.ended_at ? ` · ended ${dateTime(task.ended_at)}` : ""}` : "Not started yet"}
              >
                <Clock className="h-3.5 w-3.5" />
                Runtime
                <span className="font-mono font-medium text-foreground">{task.started_at ? runtime(task.started_at, task.ended_at) : "—"}</span>
              </span>
              {usage && (
                <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground" title="Total model tokens used by this task">
                  <Coins className="h-3.5 w-3.5" />
                  {(
                    [
                      ["In", usage.input_tokens],
                      ["Cache", usage.cache_read_tokens],
                      ["Out", usage.output_tokens],
                    ] as const
                  ).map(([label, value], index) => (
                    <span key={label}>
                      {index > 0 && "· "}
                      {label} <span className="font-mono font-medium text-foreground">{compactNumber(value ?? 0)}</span>
                    </span>
                  ))}
                </span>
              )}
            </div>
          )}
        </div>
        <nav className="-mb-px mt-2 flex gap-1 overflow-x-auto" role="tablist" aria-label="Task sections">
          {TABS.map((t) => (
            <button
              key={t.value}
              role="tab"
              aria-selected={t.value === tab}
              onClick={() => select(t.value)}
              className={cn(
                "whitespace-nowrap border-b-2 px-2.5 py-2 text-sm transition-colors",
                t.value === tab ? "border-brand font-medium text-brand" : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </header>

      <div className="shrink-0 space-y-2 px-5 empty:hidden [&:not(:empty)]:pt-3">
        {task && taskState(task) === "paused" && task.deadline_at && (
          <Notice>Task deadline {dateTime(task.deadline_at)}. Time spent paused counts toward the deadline.</Notice>
        )}
        <ErrorText message={resource.error} />
        {resource.error && task && <Notice>Showing the last successful snapshot. Controls are unavailable until the connection recovers.</Notice>}
      </div>

      {task ? (
        <div className={cn("min-h-0 flex-1", current.fill ? "flex flex-col p-3" : "overflow-y-auto px-5 py-4")}>
          {current.render(id, task)}
        </div>
      ) : (
        <Empty title={resource.error ? "Task unavailable" : "Loading task…"}>Check the connection or return to the task list.</Empty>
      )}
    </div>
  );
}
