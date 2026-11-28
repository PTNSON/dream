"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowDown, ArrowUp, ArrowUpDown, ExternalLink, Plus, RefreshCw, Search } from "lucide-react";
import { Button, Card, Empty, ErrorText, Input, Notice, Pager, Progress, Select, SeverityCounts, StatusPill, Td, Th } from "@/components/ui";
import { CreateTask } from "@/components/tasks/create-task";
import { TaskActions } from "@/components/tasks/task-actions";
import { useTaskResource } from "@/lib/task-client";
import { compactNumber, dateTime, runtime, taskState, type PageInfo, type Task } from "@/lib/task-types";
import { cn } from "@/lib/utils";

const STATUS_OPTIONS = [
  ["all", "All statuses"], ["running", "Running"], ["paused", "Paused"], ["queued", "Queued"], ["ready", "Ready"],
  ["draft", "Draft"], ["achieved", "Completed"], ["stopped", "Stopped"], ["failed", "Failed"], ["timeout", "Timed out"], ["stalled", "Stalled"],
].map(([value, label]) => ({ value, label }));

type SortKey = "id" | "goal" | "state" | "progress" | "findings" | "workers" | "runtime" | "usage" | "created";
const SORT_VALUE: Record<SortKey, (t: Task) => number | string> = {
  id: (t) => Number(t.id),
  goal: (t) => t.goal.toLowerCase(),
  state: (t) => taskState(t),
  progress: (t) => (t.goals_total ? (t.goals_met ?? 0) / t.goals_total : 0),
  findings: (t) => t.findings ?? 0,
  workers: (t) => t.running_workers ?? 0,
  runtime: (t) => (t.started_at ? (t.ended_at ? new Date(t.ended_at).getTime() : Date.now()) - new Date(t.started_at).getTime() : -1),
  usage: (t) => (t.usage ? t.usage.input_tokens + t.usage.output_tokens : 0),
  created: (t) => new Date(t.created_at).getTime(),
};

export default function TasksPage() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [cursors, setCursors] = useState(["0"]);
  const [pageSize, setPageSize] = useState("25");
  const [create, setCreate] = useState(false);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean } | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(query.trim());
      setCursors(["0"]);
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);

  const params = new URLSearchParams({ limit: pageSize, after_id: cursors.at(-1)!, q: search });
  if (status !== "all") params.set("state", status);
  const resource = useTaskResource<PageInfo & { tasks: Task[]; total: number }>(`?${params}`, 10000);
  const rawRows = resource.data?.tasks ?? [];
  const rows = useMemo(() => {
    if (!sort) return rawRows;
    const value = SORT_VALUE[sort.key];
    return [...rawRows].sort((a, b) => {
      const x = value(a), y = value(b);
      return (x < y ? -1 : x > y ? 1 : 0) * (sort.desc ? -1 : 1);
    });
  }, [rawRows, sort]);
  const offset = (cursors.length - 1) * Number(pageSize);

  const header = (key: SortKey, label: string, className?: string) => (
    <Th className={className}>
      <button
        className="inline-flex items-center gap-1 hover:text-foreground"
        onClick={() => setSort((s) => (s?.key === key ? (s.desc ? null : { key, desc: true }) : { key, desc: false }))}
      >
        {label}
        {sort?.key === key ? (sort.desc ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />) : <ArrowUpDown className="h-3 w-3 opacity-40" />}
      </button>
    </Th>
  );

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[1400px] space-y-5 px-6 py-6">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Tasks</h1>
            <p className="text-sm text-muted-foreground">Run agents, follow progress and review their results.</p>
          </div>
          <div className="flex gap-2">
            <Button size="md" onClick={resource.reload} disabled={resource.loading}>
              <RefreshCw className={cn("h-4 w-4", resource.loading && "animate-spin")} /> Refresh
            </Button>
            <Button size="md" variant="primary" onClick={() => setCreate(true)}>
              <Plus className="h-4 w-4" /> New task
            </Button>
          </div>
        </header>

        <ErrorText message={resource.error} />
        {resource.error && resource.data && <Notice>Showing the last successful snapshot.</Notice>}

        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border p-3">
            <div className="flex flex-1 flex-wrap items-center gap-2">
              <div className="relative min-w-[240px] flex-1 sm:max-w-sm">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
                <Input aria-label="Search tasks" value={query} maxLength={200} onChange={(e) => setQuery(e.target.value)} placeholder="Search tasks" className="pl-9" />
              </div>
              <Select
                aria-label="Task status"
                value={status}
                options={STATUS_OPTIONS}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setCursors(["0"]);
                }}
              />
            </div>
            <span className="text-xs text-muted-foreground">
              {resource.loading ? "Updating…" : `${resource.data?.total ?? rows.length} tasks · ${rows.length} on this page`} · Updates every 10s
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-border bg-muted/60">
                <tr>
                  {header("id", "ID", "pl-4")}
                  {header("goal", "Task")}
                  {header("state", "Status")}
                  {header("progress", "Goal progress")}
                  {header("findings", "Findings")}
                  {header("workers", "Workers")}
                  {header("runtime", "Runtime")}
                  {header("usage", "Token usage")}
                  {header("created", "Created")}
                  <Th className="pr-4 text-right">Actions</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((task) => (
                  <tr
                    key={String(task.id)}
                    onClick={() => router.push(`/tasks/${task.id}`)}
                    className="group cursor-pointer border-b border-border/70 transition-colors last:border-0 hover:bg-muted/50"
                  >
                    <Td className="pl-4">
                      <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs text-muted-foreground">#{String(task.id)}</span>
                    </Td>
                    <Td className="max-w-[380px]">
                      <Link href={`/tasks/${task.id}`} onClick={(e) => e.stopPropagation()} className="line-clamp-1 font-medium group-hover:text-brand" title={task.goal}>
                        {task.goal}
                      </Link>
                      {task.description && <p className="line-clamp-1 text-xs text-muted-foreground" title={task.description}>{task.description}</p>}
                    </Td>
                    <Td>
                      <StatusPill value={taskState(task)} />
                    </Td>
                    <Td className="w-36">
                      <div className="flex items-center gap-2">
                        <Progress value={task.goals_met ?? 0} max={task.goals_total || 1} />
                        <span className="shrink-0 font-mono text-xs text-muted-foreground">{task.goals_met ?? 0}/{task.goals_total ?? 0}</span>
                      </div>
                    </Td>
                    <Td>
                      <SeverityCounts counts={task} />
                    </Td>
                    <Td className="whitespace-nowrap text-xs">
                      <span className={cn("font-mono font-semibold", task.running_workers ? "text-emerald-600" : "text-muted-foreground")}>{task.running_workers ?? 0}</span>
                      <span className="text-muted-foreground"> running</span>
                    </Td>
                    <Td className="whitespace-nowrap font-mono text-xs">{runtime(task.started_at, task.ended_at)}</Td>
                    <Td className="whitespace-nowrap">
                      {task.usage ? (
                        <>
                          <div className="font-mono text-xs font-medium">{compactNumber(task.usage.input_tokens + task.usage.output_tokens)}</div>
                          <div className="text-[11px] text-muted-foreground">
                            In {compactNumber(task.usage.input_tokens)} · Out {compactNumber(task.usage.output_tokens)}
                          </div>
                        </>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </Td>
                    <Td className="whitespace-nowrap text-xs text-muted-foreground">{dateTime(task.created_at)}</Td>
                    <Td className="pr-4">
                      <div className="flex justify-end gap-0.5">
                        <Link
                          href={`/tasks/${task.id}`}
                          title="Open task"
                          aria-label={`View task ${task.id}`}
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </Link>
                        <TaskActions task={task} onUpdate={resource.reload} disabled={Boolean(resource.error)} compact />
                      </div>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!rows.length && (
            <Empty
              title={
                resource.error ? "Tasks unavailable" : resource.loading ? "Loading tasks…" : search || status !== "all" ? "No matching tasks" : "No tasks yet"
              }
            >
              {resource.error ? "Refresh once the backend is available." : "Create a task with an objective and target to get started."}
            </Empty>
          )}
          <Pager
            more={Boolean(resource.data?.has_more)}
            loading={resource.loading}
            canPrevious={cursors.length > 1}
            onPrevious={() => setCursors((c) => c.slice(0, -1))}
            onNext={() => resource.data?.next_after_id && setCursors((c) => [...c, resource.data!.next_after_id!])}
          >
            <div className="flex items-center gap-2">
              <Select
                aria-label="Rows per page"
                className="h-7 text-xs"
                value={pageSize}
                onChange={(e) => {
                  setPageSize(e.target.value);
                  setCursors(["0"]);
                }}
                options={["25", "50", "100"].map((v) => ({ value: v, label: `${v} / page` }))}
              />
              <span>
                {rows.length ? `${offset + 1}–${offset + rows.length} of ${resource.data?.total ?? rows.length}` : "0 records"} · Sort applies within page
              </span>
            </div>
          </Pager>
        </Card>
      </div>
      <CreateTask open={create} onOpenChange={setCreate} sourceTasks={rawRows} />
    </div>
  );
}
