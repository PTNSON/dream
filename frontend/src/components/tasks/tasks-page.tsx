"use client";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { PlusIcon } from "@phosphor-icons/react/dist/csr/Plus";
import { ArrowClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowClockwise";
import { useTaskResource } from "@/lib/task-client";
import {
  dateTime,
  runtime,
  compactNumber,
  taskState,
  type Task,
  type PageInfo,
} from "@/lib/task-types";
import { Card } from "../ui/card";
import { DashboardSearch, DashboardSelect } from "../ui/dashboard-controls";
import { TaskShell } from "./task-shell";
import { CreateTask } from "./create-task";
import { TaskQuickActions } from "./task-quick-actions";
import {
  TaskButton,
  TaskEmpty,
  TaskError,
  TaskPager,
  TaskStatus,
  TaskTable,
} from "./task-ui";
import styles from "./tasks.module.css";
import workspace from "./workspace.module.css";

export function TasksPage() {
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [cursors, setCursors] = useState(["0"]);
  const [create, setCreate] = useState(false);
  const [pageSize, setPageSize] = useState("25");
  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(query.trim());
      setCursors(["0"]);
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);
  const params = new URLSearchParams({
    limit: pageSize,
    after_id: cursors[cursors.length - 1],
    q: search,
  });
  if (status !== "all") params.set("state", status);
  const resource = useTaskResource<PageInfo & { tasks: Task[]; total: number }>(
    `?${params}`,
    10000,
  );
  const rows = resource.data?.tasks ?? [];
  const columns = useMemo<ColumnDef<Task>[]>(
    () => [
      {
        accessorKey: "id",
        header: "ID",
        cell: ({ row }) => (
          <span className={workspace.idPill}>#{row.original.id}</span>
        ),
      },
      {
        accessorKey: "goal",
        header: "Task",
        cell: ({ row }) => (
          <>
            <Link
              className={styles.taskLink}
              href={`/tasks/${String(row.original.id)}`}
            >
              {row.original.goal}
            </Link>
            {row.original.description && (
              <span className={styles.taskDescription}>
                {row.original.description}
              </span>
            )}
          </>
        ),
      },
      {
        id: "state",
        accessorFn: taskState,
        header: "Status",
        cell: ({ row }) => <TaskStatus value={taskState(row.original)} />,
      },
      {
        id: "progress",
        header: "Goal progress",
        accessorFn: (task) =>
          task.goals_total ? task.goals_met! / task.goals_total : 0,
        cell: ({ row }) => (
          <div className={workspace.progressCell}>
            <progress
              aria-label={`Task ${row.original.id} goal progress`}
              max={row.original.goals_total || 1}
              value={row.original.goals_met ?? 0}
            />
            <span>
              {row.original.goals_met ?? 0}/{row.original.goals_total ?? 0}
            </span>
          </div>
        ),
      },
      {
        id: "findings",
        header: "Findings",
        accessorKey: "findings",
        cell: ({ row }) => (
          <div
            className={workspace.findingCounts}
            title="Critical / High / Medium / Low · Confirmed findings"
          >
            <span>{row.original.critical ?? 0}</span>/
            <span>{row.original.high ?? 0}</span>/
            <span>{row.original.medium ?? 0}</span>/
            <span>{row.original.low ?? 0}</span>
          </div>
        ),
      },
      {
        accessorKey: "running_workers",
        header: "Workers",
        cell: ({ row }) => (
          <span
            className={workspace.workerCount}
            data-active={Boolean(row.original.running_workers)}
          >
            {row.original.running_workers ?? 0}
            <small> running</small>
          </span>
        ),
      },
      {
        id: "runtime",
        header: "Runtime",
        accessorFn: (task) => task.started_at,
        cell: ({ row }) =>
          runtime(row.original.started_at, row.original.ended_at),
      },
      {
        id: "usage",
        header: "Token usage",
        accessorFn: (task) =>
          task.usage ? task.usage.input_tokens + task.usage.output_tokens : 0,
        cell: ({ row }) =>
          row.original.usage ? (
            <>
              <span>
                {compactNumber(
                  row.original.usage.input_tokens +
                    row.original.usage.output_tokens,
                )}
              </span>
              <small className={workspace.tokenMeta}>
                In {compactNumber(row.original.usage.input_tokens)} · Out{" "}
                {compactNumber(row.original.usage.output_tokens)}
              </small>
            </>
          ) : (
            "—"
          ),
      },
      {
        accessorKey: "created_at",
        header: "Created",
        cell: ({ row }) => dateTime(row.original.created_at),
      },
      {
        id: "open",
        header: "Actions",
        enableSorting: false,
        cell: ({ row }) => (
          <TaskQuickActions
            task={row.original}
            onUpdate={resource.reload}
            disabled={Boolean(resource.error)}
          />
        ),
      },
    ],
    [resource.error, resource.reload],
  );
  return (
    <TaskShell>
      <div className={styles.heading}>
        <div>
          <h1>Tasks</h1>
          <p>Run agents, follow progress and review their results.</p>
        </div>
        <div className={styles.actions}>
          <TaskButton onClick={resource.reload} disabled={resource.loading}>
            <ArrowClockwiseIcon size={15} aria-hidden="true" />
            Refresh
          </TaskButton>
          <TaskButton variant="primary" onClick={() => setCreate(true)}>
            <PlusIcon size={16} weight="bold" aria-hidden="true" />
            New task
          </TaskButton>
        </div>
      </div>
      <TaskError message={resource.error} />
      {resource.error && resource.data && (
        <p className={styles.help}>Showing the last successful snapshot.</p>
      )}
      <Card className={`${styles.card} ${workspace.taskList}`}>
        <div className={styles.toolbar}>
          <div>
            <DashboardSearch
              aria-label="Search tasks"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search tasks"
              maxLength={200}
            />
            <DashboardSelect
              label="Task status"
              value={status}
              onValueChange={(value) => {
                setStatus(value);
                setCursors(["0"]);
              }}
              options={[
                { value: "all", label: "All statuses" },
                { value: "running", label: "Running" },
                { value: "paused", label: "Paused" },
                { value: "queued", label: "Queued" },
                { value: "ready", label: "Ready" },
                { value: "draft", label: "Draft" },
                { value: "achieved", label: "Completed" },
                { value: "stopped", label: "Stopped" },
                { value: "failed", label: "Failed" },
                { value: "timeout", label: "Timed out" },
                { value: "stalled", label: "Stalled" },
              ]}
            />
          </div>
          <span className={styles.muted}>
            {resource.loading
              ? "Updating…"
              : `${resource.data?.total ?? rows.length} tasks · ${rows.length} on this page`}{" "}
            · Updates every 10s
          </span>
        </div>
        <TaskTable label="Task list" rows={rows} columns={columns} />
        {!rows.length && (
          <TaskEmpty
            title={
              resource.error
                ? "Tasks unavailable"
                : resource.loading
                  ? "Loading tasks…"
                  : search || status !== "all"
                    ? "No matching tasks"
                    : "No tasks yet"
            }
          >
            {resource.error
              ? "Refresh once the backend is available."
              : "Create a task with an objective and scope to get started."}
          </TaskEmpty>
        )}
        <div className={workspace.listFooter}>
          <div className={workspace.inline}>
            <DashboardSelect
              label="Rows per page"
              value={pageSize}
              onValueChange={(value) => {
                setPageSize(value);
                setCursors(["0"]);
              }}
              options={["25", "50", "100"].map((value) => ({
                value,
                label: `${value} / page`,
              }))}
            />
            <span className={styles.muted}>
              {rows.length
                ? `${(cursors.length - 1) * Number(pageSize) + 1}–${(cursors.length - 1) * Number(pageSize) + rows.length} of ${resource.data?.total ?? rows.length}`
                : "0 records"}{" "}
              · Sort within page
            </span>
          </div>
          <TaskPager
            more={Boolean(resource.data?.has_more)}
            loading={resource.loading}
            canPrevious={cursors.length > 1}
            onPrevious={() => setCursors((values) => values.slice(0, -1))}
            onNext={() => {
              if (resource.data?.next_after_id)
                setCursors((values) => [
                  ...values,
                  resource.data!.next_after_id!,
                ]);
            }}
          />
        </div>
      </Card>
      <CreateTask open={create} onOpenChange={setCreate} sourceTasks={rows} />
    </TaskShell>
  );
}
