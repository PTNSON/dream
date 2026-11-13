"use client";

import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { BrainIcon } from "@phosphor-icons/react/dist/csr/Brain";
import { compactNumber, dateTime, runtime, type Session } from "@/lib/task-types";
import { recordedText } from "../tasks/task-panels";
import {
  PageHeading,
  Refresh,
  Tag,
  Empty,
  Sheet,
  DataTable,
  ErrorMessage,
} from "../system/system-ui";
import { useTaskList, TaskPicker } from "./task-picker";
import {
  useTaskSessions,
  useSessionEvents,
  toLlmRecord,
  stateTone,
  type LlmRecord,
} from "./agent-records";
import styles from "../system/system.module.css";

function kindTone(kind: string) {
  if (kind === "model_response") return "green";
  if (kind === "model_error") return "red";
  return "neutral";
}

function kindLabel(kind: string) {
  if (kind === "model_request") return "request";
  if (kind === "model_response") return "response";
  if (kind === "model_error") return "error";
  return kind;
}

export function LlmRecordingsPage() {
  const { tasks, error: taskError, reload: reloadTasks } = useTaskList();
  const [taskId, setTaskId] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [selected, setSelected] = useState<LlmRecord | null>(null);
  const sessions = useTaskSessions(taskId);
  const events = useSessionEvents(taskId, sessionId);

  const records = useMemo(
    () =>
      events.rows
        .filter((event) => event.kind.startsWith("model_"))
        .map(toLlmRecord)
        .sort((a, b) => (BigInt(a.id) < BigInt(b.id) ? -1 : 1)),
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
            {String(row.original.id) === sessionId ? "Selected" : "View calls"}
          </button>
        ),
      },
    ],
    [sessionId],
  );

  const recordColumns = useMemo<ColumnDef<LlmRecord>[]>(
    () => [
      {
        accessorKey: "created_at",
        header: "Time",
        cell: ({ row }) => dateTime(row.original.created_at),
      },
      {
        accessorKey: "kind",
        header: "Kind",
        cell: ({ row }) => (
          <Tag tone={kindTone(row.original.kind)}>
            {kindLabel(row.original.kind)}
          </Tag>
        ),
      },
      {
        accessorKey: "model",
        header: "Model",
        cell: ({ row }) => (
          <span className={styles.mono} title={row.original.model ?? ""}>
            {row.original.model ?? "—"}
          </span>
        ),
      },
      {
        accessorKey: "inputTokens",
        header: "In",
        cell: ({ row }) =>
          row.original.inputTokens == null
            ? "—"
            : compactNumber(row.original.inputTokens),
      },
      {
        accessorKey: "outputTokens",
        header: "Out",
        cell: ({ row }) =>
          row.original.outputTokens == null
            ? "—"
            : compactNumber(row.original.outputTokens),
      },
      {
        accessorKey: "cacheRead",
        header: "Cache read",
        cell: ({ row }) =>
          row.original.cacheRead == null
            ? "—"
            : compactNumber(row.original.cacheRead),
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

  const text = selected ? recordedText(selected.event) : "";

  return (
    <>
      <PageHeading
        title="LLM recordings"
        description="Every recorded model exchange with its token usage — open one to read the full response and raw record."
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
          Model exchanges are recorded per task. Select one above to browse its
          sessions.
        </Empty>
      )}
      {sessionId && (
        <>
          <div className={styles.sectionHeading}>
            <h2>
              <BrainIcon size={16} aria-hidden={true} /> Model calls · session #
              {sessionId}
            </h2>
          </div>
          <ErrorMessage message={events.error} />
          {records.length ? (
            <DataTable
              rows={records}
              columns={recordColumns}
              label="Model recordings"
            />
          ) : events.loading ? (
            <p className={styles.loading} role="status">
              Loading model recordings…
            </p>
          ) : (
            <Empty title="No model calls in this session">
              This agent session recorded no model exchange.
            </Empty>
          )}
          {events.more && (
            <div className={styles.tableFooter} style={{ borderTop: 0 }}>
              <span>More model history is available for this session.</span>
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
        title={selected ? `Model ${kindLabel(selected.kind)}` : "Model recording"}
        description="The recorded exchange exactly as the model produced it."
        wide
      >
        {selected && (
          <div className={styles.editorBody}>
            <div className={styles.cardMeta} style={{ marginBottom: 16 }}>
              <Tag tone={kindTone(selected.kind)}>
                {kindLabel(selected.kind)}
              </Tag>
              {selected.model && <Tag tone="blue">{selected.model}</Tag>}
              <span>session #{sessionId}</span>
              <span>{dateTime(selected.created_at)}</span>
              {selected.inputTokens != null && (
                <span>in {compactNumber(selected.inputTokens)}</span>
              )}
              {selected.outputTokens != null && (
                <span>out {compactNumber(selected.outputTokens)}</span>
              )}
              {selected.cacheRead != null && (
                <span>cache {compactNumber(selected.cacheRead)}</span>
              )}
            </div>
            {text && (
              <>
                <h3 className={styles.formSection}>Response text</h3>
                <pre className={styles.code}>{text}</pre>
              </>
            )}
            <h3 className={styles.formSection} style={{ marginTop: 20 }}>
              Raw record
            </h3>
            <pre className={styles.code}>
              {JSON.stringify(selected.event.data, null, 2)}
            </pre>
          </div>
        )}
      </Sheet>
    </>
  );
}
