"use client";

import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { WrenchIcon } from "@phosphor-icons/react/dist/csr/Wrench";
import { dateTime, runtime, type Session } from "@/lib/task-types";
import {
  PageHeading,
  Refresh,
  Tag,
  Empty,
  Sheet,
  DataTable,
  ErrorMessage,
  Notice,
} from "../system/system-ui";
import { useTaskList, TaskPicker } from "./task-picker";
import {
  useTaskSessions,
  useSessionEvents,
  pairToolRuns,
  stateTone,
  type ToolRun,
} from "./agent-records";
import styles from "../system/system.module.css";

export function ToolExecutionsPage() {
  const { tasks, error: taskError, reload: reloadTasks } = useTaskList();
  const [taskId, setTaskId] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [selected, setSelected] = useState<ToolRun | null>(null);
  const sessions = useTaskSessions(taskId);
  const events = useSessionEvents(taskId, sessionId);

  const runs = useMemo(
    () => pairToolRuns(events.rows),
    [events.rows],
  );

  const sessionColumns = useMemo<ColumnDef<Session>[]>(
    () => [
      {
        accessorKey: "id",
        header: "Session",
        cell: ({ row }) => (
          <span className={styles.mono}>#{row.original.id}</span>
        ),
      },
      {
        accessorKey: "agent",
        header: "Agent",
        cell: ({ row }) => <Tag tone="violet">{row.original.agent}</Tag>,
      },
      {
        accessorKey: "phase",
        header: "Phase",
      },
      {
        accessorKey: "state",
        header: "State",
        cell: ({ row }) => (
          <Tag tone={stateTone(row.original.state)}>{row.original.state}</Tag>
        ),
      },
      {
        id: "duration",
        header: "Duration",
        cell: ({ row }) =>
          runtime(row.original.created_at, row.original.ended_at),
      },
      {
        accessorKey: "created_at",
        header: "Started",
        cell: ({ row }) => dateTime(row.original.created_at),
      },
      {
        id: "actions",
        header: "",
        cell: ({ row }) => (
          <button
            type="button"
            className={styles.textButton}
            onClick={() => setSessionId(String(row.original.id))}
          >
            {String(row.original.id) === sessionId ? "Selected" : "View tools"}
          </button>
        ),
      },
    ],
    [sessionId],
  );

  const runColumns = useMemo<ColumnDef<ToolRun>[]>(
    () => [
      {
        accessorKey: "tool",
        header: "Tool",
        cell: ({ row }) => (
          <span className={styles.mono} title={row.original.tool}>
            {row.original.tool}
          </span>
        ),
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: ({ row }) => (
          <Tag
            tone={
              row.original.status === "error"
                ? "red"
                : row.original.status === "ok"
                  ? "green"
                  : "amber"
            }
          >
            {row.original.status === "running" ? "running" : row.original.status}
          </Tag>
        ),
      },
      {
        id: "duration",
        header: "Duration",
        cell: ({ row }) =>
          runtime(row.original.started_at, row.original.ended_at),
      },
      {
        accessorKey: "started_at",
        header: "Time",
        cell: ({ row }) => dateTime(row.original.started_at),
      },
      {
        id: "actions",
        header: "",
        cell: ({ row }) => (
          <button
            type="button"
            className={styles.textButton}
            onClick={() => setSelected(row.original)}
          >
            Inspect
          </button>
        ),
      },
    ],
    [],
  );

  return (
    <>
      <PageHeading
        title="Tool executions"
        description="Every tool call recorded by planner and worker sessions — open one to inspect its arguments and raw recorded result."
      >
        <Refresh
          onClick={() => {
            void sessions.reload();
            void events.reload();
            void reloadTasks();
          }}
          busy={sessions.loading || events.loading}
        />
      </PageHeading>
      <div className={styles.toolbar}>
        <TaskPicker
          tasks={tasks}
          value={taskId}
          onChange={(id) => {
            setTaskId(id || null);
            setSessionId(null);
            setSelected(null);
          }}
        />
        <span>
          {taskId
            ? `${sessions.rows.length} recorded sessions`
            : "Choose a task"}
        </span>
      </div>
      <ErrorMessage message={taskError ?? sessions.error} />
      {taskId ? (
        sessions.rows.length ? (
          <DataTable
            rows={sessions.rows}
            columns={sessionColumns}
            label="Agent sessions"
          />
        ) : sessions.loading ? (
          <p className={styles.loading} role="status">
            Loading sessions…
          </p>
        ) : (
          <Empty title="No recorded sessions">
            No agent session has been recorded for task #{taskId} yet.
          </Empty>
        )
      ) : (
        <Empty title="Pick a task">
          Tool executions are recorded per task. Select one above to browse its
          sessions.
        </Empty>
      )}
      {sessionId && (
        <>
          <div className={styles.sectionHeading}>
            <h2>
              <WrenchIcon size={16} aria-hidden={true} /> Tool calls · session #
              {sessionId}
            </h2>
          </div>
          <ErrorMessage message={events.error} />
          {runs.length ? (
            <DataTable
              rows={runs}
              columns={runColumns}
              label="Tool executions"
            />
          ) : events.loading ? (
            <p className={styles.loading} role="status">
              Loading tool executions…
            </p>
          ) : (
            <Empty title="No tool calls in this session">
              This agent session recorded no tool activity.
            </Empty>
          )}
          {events.more && (
            <div className={styles.tableFooter} style={{ borderTop: 0 }}>
              <span>More tool history is available for this session.</span>
              <button
                type="button"
                className={styles.textButton}
                disabled={events.loading}
                onClick={() => events.loadMore()}
              >
                Load more
              </button>
            </div>
          )}
        </>
      )}
      <Sheet
        open={!!selected}
        onClose={() => setSelected(null)}
        title={selected ? selected.tool : "Tool execution"}
        description="Arguments and result exactly as the agent recorded them."
        wide
      >
        {selected && (
          <div className={styles.editorBody}>
            <div className={styles.cardMeta} style={{ marginBottom: 16 }}>
              <Tag
                tone={
                  selected.status === "error"
                    ? "red"
                    : selected.status === "ok"
                      ? "green"
                      : "amber"
                }
              >
                {selected.status}
              </Tag>
              <span>session #{sessionId}</span>
              <span>{dateTime(selected.started_at)}</span>
              {selected.ended_at && (
                <span>
                  took {runtime(selected.started_at, selected.ended_at)}
                </span>
              )}
            </div>
            <h3 className={styles.formSection}>Arguments</h3>
            <pre className={styles.code}>
              {JSON.stringify(selected.start.data.input ?? selected.start.data, null, 2)}
            </pre>
            <h3 className={styles.formSection} style={{ marginTop: 20 }}>
              Result
            </h3>
            {selected.end ? (
              <pre className={styles.code}>
                {JSON.stringify(
                  selected.end.kind === "tool_error"
                    ? selected.end.data
                    : (selected.end.data.output ?? selected.end.data),
                  null,
                  2,
                )}
              </pre>
            ) : (
              <div>
                <Notice>No recorded result yet — the call was still in flight.</Notice>
              </div>
            )}
          </div>
        )}
      </Sheet>
    </>
  );
}
