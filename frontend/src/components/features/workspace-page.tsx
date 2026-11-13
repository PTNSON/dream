"use client";

import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { FolderSimpleIcon } from "@phosphor-icons/react/dist/csr/FolderSimple";
import { FileIcon } from "@phosphor-icons/react/dist/csr/File";
import { taskRequest, useTaskResource } from "@/lib/task-client";
import { compactNumber, dateTime } from "@/lib/task-types";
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
import styles from "../system/system.module.css";

type ArtifactItem = {
  path: string;
  is_dir: boolean;
  size: number | null;
  modified_at: string;
};
type ArtifactListing = {
  task_id: string;
  root: string;
  items: ArtifactItem[];
  truncated: boolean;
};

const TEXT_EXTENSIONS = /\.(txt|md|json|csv|log|xml|html?|js|ts|py|ya?ml|ini|env|sql|sh|toml)$/i;
const PREVIEW_LIMIT = 200000;

function encodeArtifactPath(path: string) {
  return path.split("/").map(encodeURIComponent).join("/");
}

export function WorkspacePage() {
  const { tasks, error: taskError, reload: reloadTasks } = useTaskList();
  const [taskId, setTaskId] = useState<string | null>(null);
  const [selected, setSelected] = useState<ArtifactItem | null>(null);
  const [content, setContent] = useState<string | null>(null);
  const [loadingContent, setLoadingContent] = useState(false);
  const listing = useTaskResource<ArtifactListing>(
    taskId ? `/${taskId}/artifacts` : null,
  );

  const items = listing.data?.items ?? [];

  async function openFile(item: ArtifactItem) {
    if (!taskId || item.is_dir) return;
    setSelected(item);
    setContent(null);
    setLoadingContent(true);
    try {
      const payload = await taskRequest<unknown>(
        `/${taskId}/artifacts/${encodeArtifactPath(item.path)}`,
      );
      // JSON artifacts arrive already parsed by the request helper; other
      // types come back as plain text.
      const text =
        typeof payload === "string"
          ? payload
          : JSON.stringify(payload, null, 2);
      setContent(text.slice(0, PREVIEW_LIMIT));
    } catch {
      setContent(null);
    } finally {
      setLoadingContent(false);
    }
  }

  const columns = useMemo<ColumnDef<ArtifactItem>[]>(
    () => [
      {
        accessorKey: "path",
        header: "Path",
        cell: ({ row }) =>
          row.original.is_dir ? (
            <span className={styles.mono}>
              <FolderSimpleIcon
                size={14}
                aria-hidden={true}
                style={{ verticalAlign: -2, marginRight: 6 }}
              />
              {row.original.path}
            </span>
          ) : (
            <span className={styles.mono} title={row.original.path}>
              <FileIcon
                size={14}
                aria-hidden={true}
                style={{ verticalAlign: -2, marginRight: 6 }}
              />
              {row.original.path}
            </span>
          ),
      },
      {
        accessorKey: "is_dir",
        header: "Type",
        cell: ({ row }) => (
          <Tag tone={row.original.is_dir ? "neutral" : "blue"}>
            {row.original.is_dir ? "folder" : "file"}
          </Tag>
        ),
      },
      {
        accessorKey: "size",
        header: "Size",
        cell: ({ row }) =>
          row.original.size == null
            ? "—"
            : `${compactNumber(row.original.size)} bytes`,
      },
      {
        accessorKey: "modified_at",
        header: "Modified",
        cell: ({ row }) => dateTime(row.original.modified_at),
      },
      {
        id: "actions",
        header: "",
        cell: ({ row }) =>
          row.original.is_dir ? null : (
            <button
              type="button"
              className={styles.textButton}
              onClick={() => void openFile(row.original)}
            >
              View
            </button>
          ),
      },
    ],
    [taskId],
  );

  const previewable = selected ? TEXT_EXTENSIONS.test(selected.path) : false;

  return (
    <>
      <PageHeading
        title="Workspace"
        description="Files the engine wrote while working on a task — command output, reports and other run artifacts kept in the task workspace."
      >
        <Refresh
          onClick={() => {
            void listing.reload();
            void reloadTasks();
          }}
          busy={listing.loading}
        />
      </PageHeading>
      <div className={styles.toolbar}>
        <TaskPicker
          tasks={tasks}
          value={taskId}
          onChange={(id) => {
            setTaskId(id || null);
            setSelected(null);
            setContent(null);
          }}
        />
        <span>
          {taskId ? `${items.length} workspace entries` : "Choose a task"}
        </span>
      </div>
      <ErrorMessage message={taskError ?? listing.error} />
      {taskId ? (
        items.length ? (
          <>
            <DataTable
              rows={items}
              columns={columns}
              label="Workspace files"
            />
            {listing.data?.truncated && (
              <div style={{ marginTop: 12 }}>
                <Notice>
                  Only the first {items.length} entries are shown; the workspace
                  holds more files for this task.
                </Notice>
              </div>
            )}
          </>
        ) : listing.loading ? (
          <p className={styles.loading} role="status">
            Loading workspace…
          </p>
        ) : (
          <Empty title="No workspace files">
            The engine has not written any artifacts for task #{taskId} yet.
          </Empty>
        )
      ) : (
        <Empty title="Pick a task">
          Workspace files are kept per task. Select one above to browse what the
          engine wrote.
        </Empty>
      )}
      <Sheet
        open={!!selected}
        onClose={() => setSelected(null)}
        title={selected ? selected.path : "Artifact"}
        description="Workspace file recorded during the task run."
        wide
      >
        {selected && (
          <div className={styles.editorBody}>
            <div className={styles.cardMeta} style={{ marginBottom: 16 }}>
              <Tag tone="blue">file</Tag>
              <span>root {listing.data?.root}</span>
              <span>{dateTime(selected.modified_at)}</span>
              {selected.size != null && (
                <span>{compactNumber(selected.size)} bytes</span>
              )}
            </div>
            {loadingContent ? (
              <p className={styles.loading} role="status">
                Loading file…
              </p>
            ) : content != null && previewable ? (
              <pre className={styles.code}>{content}</pre>
            ) : content != null ? (
              <div>
                <Notice>
                  This file type is not previewed inline. Use the download link
                  to open the original.
                </Notice>
              </div>
            ) : (
              <div>
                <Notice>The file could not be read from the workspace.</Notice>
              </div>
            )}
            {taskId && (
              <div className={styles.cardMeta} style={{ marginTop: 20 }}>
                <a
                  href={`/api/tasks/${taskId}/artifacts/${encodeArtifactPath(selected.path)}`}
                  download
                >
                  Download original
                </a>
              </div>
            )}
          </div>
        )}
      </Sheet>
    </>
  );
}
