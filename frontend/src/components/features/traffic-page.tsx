"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { taskRequest, useTaskPages } from "@/lib/task-client";
import { dateTime, compactNumber } from "@/lib/task-types";
import {
  PageHeading,
  Refresh,
  Tag,
  Empty,
  Input,
  Select,
  Sheet,
  DataTable,
  ErrorMessage,
  Notice,
} from "../system/system-ui";
import { useTaskList, TaskPicker } from "./task-picker";
import styles from "../system/system.module.css";

type Flow = {
  id: string;
  node_id: string | null;
  method: string;
  url: string;
  status: number | null;
  created_at: string;
  request_length: number | null;
  response_length: number | null;
};
type FlowDetail = Flow & {
  request: Record<string, unknown> | null;
  response: Record<string, unknown> | null;
};

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"];

function statusTone(status: number | null) {
  if (status == null) return "neutral";
  if (status >= 500) return "red";
  if (status >= 400) return "amber";
  if (status >= 300) return "blue";
  return "green";
}

export function TrafficPage() {
  const { tasks, error: taskError, reload: reloadTasks } = useTaskList();
  const [taskId, setTaskId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [committedQuery, setCommittedQuery] = useState("");
  const [method, setMethod] = useState("");
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState<FlowDetail | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => setCommittedQuery(query), 300);
    return () => window.clearTimeout(timer);
  }, [query]);

  const path = useMemo(() => {
    if (!taskId) return null;
    const params = new URLSearchParams();
    if (committedQuery) params.set("q", committedQuery);
    if (method) params.set("method", method);
    if (status && /^\d{3}$/.test(status)) params.set("status", status);
    const suffix = params.toString();
    return `/${taskId}/traffic${suffix ? `?${suffix}` : ""}`;
  }, [taskId, committedQuery, method, status]);

  const { rows, error, loading, reload, loadMore, more } = useTaskPages<Flow>(
    path,
    "traffic",
    0,
  );

  const openDetail = useCallback(
    async (flow: Flow) => {
      if (!taskId) return;
      try {
        const detail = await taskRequest<FlowDetail>(
          `/${taskId}/traffic/${flow.id}`,
        );
        setSelected(detail);
      } catch {
        setSelected(null);
      }
    },
    [taskId],
  );

  const columns = useMemo<ColumnDef<Flow>[]>(
    () => [
      {
        accessorKey: "created_at",
        header: "Time",
        cell: ({ row }) => dateTime(row.original.created_at),
      },
      {
        accessorKey: "method",
        header: "Method",
        cell: ({ row }) => <Tag tone="violet">{row.original.method}</Tag>,
      },
      {
        accessorKey: "url",
        header: "URL",
        cell: ({ row }) => (
          <span className={styles.mono} title={row.original.url}>
            {row.original.url.length > 100
              ? row.original.url.slice(0, 100) + "…"
              : row.original.url}
          </span>
        ),
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: ({ row }) => (
          <Tag tone={statusTone(row.original.status)}>
            {row.original.status ?? "—"}
          </Tag>
        ),
      },
      {
        accessorKey: "response_length",
        header: "Response",
        cell: ({ row }) =>
          row.original.response_length
            ? `${compactNumber(row.original.response_length)} chars`
            : "—",
      },
      {
        id: "actions",
        header: "",
        cell: ({ row }) => (
          <button
            type="button"
            className={styles.textButton}
            onClick={() => void openDetail(row.original)}
          >
            Inspect
          </button>
        ),
      },
    ],
    [openDetail],
  );

  return (
    <>
      <PageHeading
        title="Traffic"
        description="Every HTTP request and response captured through the recording proxy while a task runs — filter by method, status or content."
      >
        <Refresh
          onClick={() => {
            void reload();
            void reloadTasks();
          }}
          busy={loading}
        />
      </PageHeading>
      <div className={styles.toolbar}>
        <TaskPicker
          tasks={tasks}
          value={taskId}
          onChange={(id) => {
            setTaskId(id || null);
            setSelected(null);
          }}
        />
        <Input
          aria-label="Search traffic"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search URL or response body…"
          style={{ maxWidth: 260 }}
        />
        <Select
          label="Filter by method"
          value={method}
          onValueChange={setMethod}
          options={[
            { value: "", label: "Any method" },
            ...METHODS.map((m) => ({ value: m, label: m })),
          ]}
        />
        <Input
          aria-label="Status code"
          value={status}
          onChange={(e) =>
            setStatus(e.target.value.replace(/\D/g, "").slice(0, 3))
          }
          placeholder="Status"
          style={{ maxWidth: 110 }}
        />
        <span>{taskId ? `${rows.length} captured flows` : "Choose a task"}</span>
      </div>
      <ErrorMessage message={taskError ?? error} />
      {taskId ? (
        rows.length ? (
          <>
            <DataTable
              rows={rows}
              columns={columns}
              label="Captured traffic"
            />
            <div className={styles.tableFooter} style={{ borderTop: 0 }}>
              <span>
                {rows.length} flows loaded · task #{taskId}
              </span>
              <div className={styles.actions}>
                <Refresh onClick={() => void reload()} busy={loading} />
                {more && (
                  <Tag
                    tone={
                      rows.some((r) => (r.status ?? 0) >= 500)
                        ? "amber"
                        : "blue"
                    }
                  >
                    more available
                  </Tag>
                )}
                {more && (
                  <button
                    type="button"
                    className={styles.textButton}
                    disabled={loading}
                    onClick={() => loadMore()}
                  >
                    Load more
                  </button>
                )}
              </div>
            </div>
          </>
        ) : loading ? (
          <p className={styles.loading} role="status">
            Loading captured traffic…
          </p>
        ) : (
          <Empty title="No captured traffic">
            No HTTP flows match these filters for task #{taskId}.
          </Empty>
        )
      ) : (
        <Empty title="Pick a task">
          Traffic is recorded per task. Select one above to browse its captured
          request and response flows.
        </Empty>
      )}
      <Sheet
        open={!!selected}
        onClose={() => setSelected(null)}
        title={selected ? `${selected.method} ${selected.url}` : "Flow detail"}
        description="Full request and response captured for this exchange."
        wide
      >
        {selected && (
          <div className={styles.editorBody}>
            <div className={styles.cardMeta} style={{ marginBottom: 16 }}>
              <Tag tone={statusTone(selected.status)}>
                {selected.status ?? "—"}
              </Tag>
              <Tag tone="violet">{selected.method}</Tag>
              <span>{dateTime(selected.created_at)}</span>
              {selected.node_id && <span>node #{selected.node_id}</span>}
            </div>
            <h3 className={styles.formSection}>Request</h3>
            <pre className={styles.code}>
              {JSON.stringify(selected.request ?? {}, null, 2)}
            </pre>
            <h3 className={styles.formSection} style={{ marginTop: 20 }}>
              Response
            </h3>
            <pre className={styles.code}>
              {JSON.stringify(selected.response ?? {}, null, 2)}
            </pre>
            <div style={{ marginTop: 20 }}>
              <Notice>
                Large bodies are kept on disk for context economy; the proxy
                stores the full exchange as evidence.
              </Notice>
            </div>
          </div>
        )}
      </Sheet>
    </>
  );
}
