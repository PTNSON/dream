"use client";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import { ArrowLeftIcon } from "@phosphor-icons/react/dist/csr/ArrowLeft";
import { PlayIcon } from "@phosphor-icons/react/dist/csr/Play";
import { PauseIcon } from "@phosphor-icons/react/dist/csr/Pause";
import { StopIcon } from "@phosphor-icons/react/dist/csr/Stop";
import { ArrowClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowClockwise";
import { XIcon } from "@phosphor-icons/react/dist/csr/X";
import { taskRequest, useTaskResource } from "@/lib/task-client";
import { dateTime, taskActions, taskState, type Task } from "@/lib/task-types";
import { TaskShell } from "./task-shell";
import {
  TaskConfirmation,
  TaskEmpty,
  TaskError,
  TaskStatus,
  TaskTabs,
} from "./task-ui";
import { TaskOverview, TaskFindings, TaskReport } from "./task-panels";
import { SessionWorkspace } from "./session-workspace";
import { Button, buttonVariants } from "../ui/button";
import styles from "./tasks.module.css";

const TaskGraph = dynamic(
  () => import("./task-graphs").then((module) => module.TaskGraph),
  { ssr: false, loading: () => <TaskEmpty title="Loading graph workspace…" /> },
);
const TaskCoverageGraph = dynamic(
  () =>
    import("./task-coverage-graph").then((module) => module.TaskCoverageGraph),
  { ssr: false, loading: () => <TaskEmpty title="Loading coverage graph…" /> },
);
const BroadcastBoard = dynamic(
  () => import("./task-data-panels").then((module) => module.BroadcastBoard),
  { loading: () => <TaskEmpty title="Loading board…" /> },
);
const TestAssets = dynamic(
  () => import("./task-data-panels").then((module) => module.TestAssets),
  { loading: () => <TaskEmpty title="Loading assets…" /> },
);
const TaskRetests = dynamic(
  () => import("./task-data-panels").then((module) => module.TaskRetests),
  { loading: () => <TaskEmpty title="Loading operations…" /> },
);

const actionLabels: Record<string, string> = {
  start: "Start task",
  pause: "Pause",
  resume: "Resume",
  stop: "Stop",
  queue: "Cancel queued run",
};
const taskSections = [
  "sessions",
  "overview",
  "graph",
  "broadcast",
  "findings",
  "retests",
  "assets",
  "coverage",
  "report",
];
export function TaskDetail({ id }: { id: string }) {
  const resource = useTaskResource<Task>(`/${id}/execution`);
  const [accepted, setAccepted] = useState<Task | null>(null);
  const [tab, setTab] = useState("sessions");
  useEffect(() => {
    const readTab = () => {
      const value = new URLSearchParams(window.location.search).get("tab");
      setTab(value && taskSections.includes(value) ? value : "sessions");
    };
    readTab();
    window.addEventListener("popstate", readTab);
    return () => window.removeEventListener("popstate", readTab);
  }, [id]);
  function selectTab(value: string) {
    setTab(value);
    const url = new URL(window.location.href);
    if (value === "sessions") url.searchParams.delete("tab");
    else url.searchParams.set("tab", value);
    window.history.replaceState(window.history.state, "", url);
  }
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [reason, setReason] = useState("");
  const lock = useRef(false);
  useEffect(() => {
    setAccepted(null);
  }, [resource.data]);
  const task = accepted ?? resource.data;
  async function control(action: string) {
    if (lock.current) return;
    lock.current = true;
    setPending(action);
    setError(null);
    try {
      const next = await taskRequest<Task>(`/${id}/${action}`, {
        method: action === "queue" ? "DELETE" : "POST",
        ...(action === "queue"
          ? {}
          : { body: JSON.stringify(action === "stop" ? { reason } : {}) }),
      });
      setAccepted(next);
      setConfirm(false);
      setReason("");
      resource.reload();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not change the task state.",
      );
    } finally {
      lock.current = false;
      setPending(null);
    }
  }
  const header = (
    <>
      <div className="flex min-w-0 flex-wrap items-center gap-2 pl-9">
        <Link href="/tasks" aria-label="All tasks" title="All tasks"
          className={buttonVariants({ variant: "ghost", size: "icon-sm" })}>
          <ArrowLeftIcon size={14} aria-hidden="true" />
        </Link>
        <h1 className="min-w-[7rem] flex-1 truncate text-sm font-semibold" title={task?.goal}>
          {task?.goal ?? "Task #" + id}
        </h1>
        <div className="ml-auto flex max-w-full basis-full flex-wrap items-center justify-end gap-1.5 sm:basis-auto sm:shrink-0">
          <code className="hidden rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground sm:inline">{id}</code>
          {task && <TaskStatus value={taskState(task)} />}
          <Button size="icon-sm" variant="ghost" disabled={resource.loading} aria-label="Refresh task" onClick={resource.reload}>
            <ArrowClockwiseIcon size={15} aria-hidden="true" />
          </Button>
          {task && taskActions(task).map((action) => {
            const Icon = action === "pause" ? PauseIcon : action === "stop" ? StopIcon : action === "queue" ? XIcon : PlayIcon;
            return (
              <Button key={action} size="sm"
                variant={action === "stop" || action === "queue" ? "outline" : "default"}
                disabled={Boolean(pending) || Boolean(resource.error)}
                onClick={() => action === "stop" ? setConfirm(true) : void control(action)}>
                <Icon size={14} aria-hidden="true" />
                {pending === action ? "Requesting…" : actionLabels[action]}
              </Button>
            );
          })}
        </div>
      </div>
      {task?.description && <p className="truncate text-xs text-muted-foreground" title={task.description}>{task.description}</p>}
    </>
  );
  const feedback = (
    <>
      {task && taskState(task) === "paused" && task.deadline_at && (
        <p className={styles.help}>Task deadline {dateTime(task.deadline_at)}. Time spent paused counts toward the deadline.</p>
      )}
      <TaskError message={resource.error ?? error} />
      {resource.error && resource.data && (
        <p className={styles.help}>Showing the last successful snapshot. Controls are unavailable until the connection recovers.</p>
      )}
    </>
  );
  return (
    <TaskShell detail>
      {task ? (
        <TaskTabs
          value={tab}
          onValueChange={selectTab}
          header={header}
          feedback={feedback}
          tabs={[
            {
              value: "sessions",
              label: "Session",
              fill: true,
              content: <SessionWorkspace id={id} task={task} />,
            },
            {
              value: "overview",
              label: "Overview",
              content: <TaskOverview task={task} />,
            },
            {
              value: "graph",
              label: "Exploration paths",
              fill: true,
              content: <TaskGraph id={id} />,
            },
            {
              value: "broadcast",
              label: "Broadcast board",
              content: <BroadcastBoard id={id} />,
            },
            {
              value: "findings",
              label: "Findings",
              content: <TaskFindings id={id} />,
            },
            {
              value: "retests",
              label: "Retests",
              content: <TaskRetests id={id} />,
            },
            {
              value: "assets",
              label: "Test assets",
              content: <TestAssets id={id} />,
            },
            {
              value: "coverage",
              label: "Asset coverage graph",
              fill: true,
              content: <TaskCoverageGraph id={id} />,
            },
            {
              value: "report",
              label: "Report",
              content: <TaskReport id={id} />,
            },
          ]}
        />
      ) : (
        <>
          <header className="border-b px-4 py-2.5 lg:px-6">{header}</header>
          <div className="px-4 py-4 lg:px-6">
            {feedback}
            <TaskEmpty title={resource.loading ? "Loading task…" : "Task unavailable"}>
              Check the connection or return to the task list.
            </TaskEmpty>
          </div>
        </>
      )}
      <TaskConfirmation
        open={confirm}
        onOpenChange={setConfirm}
        title="Stop this task?"
        description="This ends the task's engine run. Saved findings and history remain available. A stopped task cannot be resumed."
        pending={pending === "stop"}
        onConfirm={() => void control("stop")}
      >
        <div className={styles.field} style={{ marginTop: 16 }}>
          <label htmlFor="stop-reason">
            Reason <span className={styles.muted}>Optional</span>
          </label>
          <textarea
            id="stop-reason"
            className={styles.textarea}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            maxLength={4000}
            rows={2}
            disabled={Boolean(pending)}
          />
        </div>
        <TaskError message={error} />
      </TaskConfirmation>
    </TaskShell>
  );
}
