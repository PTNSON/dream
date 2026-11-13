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
  TaskButton,
  TaskConfirmation,
  TaskEmpty,
  TaskError,
  TaskStatus,
  TaskTabs,
} from "./task-ui";
import { TaskOverview, TaskFindings, TaskReport } from "./task-panels";
import { SessionWorkspace } from "./session-workspace";
import { compactNumber, runtime, statusLabels } from "@/lib/task-types";
import workspace from "./workspace.module.css";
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
  const summary = useTaskResource<Task>(`/${id}/summary`);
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
  return (
    <TaskShell detail>
      <div className={`${styles.heading} ${workspace.detailHeading}`}>
        <div>
          <Link href="/tasks" className={styles.back}>
            <ArrowLeftIcon size={14} aria-hidden="true" />
            All tasks
          </Link>
          <h1 className={styles.detailTitle} title={task?.goal}>
            {task?.goal ?? `Task #${id}`}
          </h1>
          <p>
            #{id} · {task?.description || "Agent task"}
          </p>
        </div>
        <div className={styles.actions}>
          {task && <TaskStatus value={taskState(task)} />}
          <TaskButton
            disabled={resource.loading}
            aria-label="Refresh task"
            onClick={resource.reload}
          >
            <ArrowClockwiseIcon size={15} aria-hidden="true" />
          </TaskButton>
          {task &&
            taskActions(task).map((action) => (
              <TaskButton
                key={action}
                disabled={Boolean(pending) || Boolean(resource.error)}
                variant={
                  action === "stop"
                    ? "danger"
                    : action === "queue"
                      ? "secondary"
                      : "primary"
                }
                onClick={() =>
                  action === "stop" ? setConfirm(true) : void control(action)
                }
              >
                {action === "pause" ? (
                  <PauseIcon size={14} aria-hidden="true" />
                ) : action === "stop" ? (
                  <StopIcon size={14} aria-hidden="true" />
                ) : action === "queue" ? (
                  <XIcon size={14} aria-hidden="true" />
                ) : (
                  <PlayIcon size={14} aria-hidden="true" />
                )}
                {pending === action ? "Requesting…" : actionLabels[action]}
              </TaskButton>
            ))}
        </div>
      </div>
      {task && taskState(task) === "paused" && task.deadline_at && (
        <p className={styles.help}>
          Task deadline: {dateTime(task.deadline_at)}. Time spent paused counts
          toward the deadline. Resuming after it expires records a timeout.
        </p>
      )}
      <TaskError message={resource.error} />
      {resource.error && resource.data && (
        <p className={styles.help}>
          Showing the last successful snapshot. Controls are unavailable until
          the connection recovers.
        </p>
      )}
      <TaskError message={error} />
      {task && !["graph", "coverage"].includes(tab) && (
        <div className={workspace.runStrip} data-state={taskState(task)}>
          <div className={workspace.runState}>
            <span className={workspace.liveDot} />
            <strong>
              {taskState(task) === "running"
                ? "Engine running"
                : taskState(task) === "paused"
                  ? "Engine paused"
                  : task.status === "open"
                    ? "Engine checkpoint"
                    : "Run finished"}
            </strong>
            <span>
              {task.status === "open"
                ? (task.phase ?? "Not initialized")
                : (statusLabels[task.status] ?? task.status)}
            </span>
          </div>
          <div>
            <span>Goals</span>
            <strong>
              {summary.data
                ? `${summary.data.goals_met}/${summary.data.goals_total}`
                : "—"}
            </strong>
          </div>
          <div>
            <span>Workers</span>
            <strong>
              {summary.data?.running_workers ?? "—"} active
              {task.workers ? ` / ${task.workers} slots` : ""}
            </strong>
          </div>
          <div>
            <span>Findings</span>
            <strong>{summary.data?.findings ?? "—"} confirmed</strong>
          </div>
          <div>
            <span>Runtime</span>
            <strong>{runtime(task.started_at, task.ended_at)}</strong>
          </div>
          <div>
            <span>Tokens</span>
            <strong>
              {summary.data?.usage
                ? compactNumber(
                    summary.data.usage.input_tokens +
                      summary.data.usage.output_tokens,
                  )
                : "—"}
            </strong>
          </div>
        </div>
      )}
      <TaskError message={summary.error} />
      {task ? (
        <TaskTabs
          value={tab}
          onValueChange={selectTab}
          tabs={[
            {
              value: "sessions",
              label: "Session",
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
              label: "Asset coverage",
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
        <TaskEmpty
          title={resource.loading ? "Loading task…" : "Task unavailable"}
        >
          Check the connection or return to the task list.
        </TaskEmpty>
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
