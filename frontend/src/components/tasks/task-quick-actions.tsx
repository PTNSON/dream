"use client";
import { useRef, useState } from "react";
import * as Tooltip from "@radix-ui/react-tooltip";
import Link from "next/link";
import { PlayIcon } from "@phosphor-icons/react/dist/csr/Play";
import { PauseIcon } from "@phosphor-icons/react/dist/csr/Pause";
import { StopIcon } from "@phosphor-icons/react/dist/csr/Stop";
import { XIcon } from "@phosphor-icons/react/dist/csr/X";
import { ArrowSquareOutIcon } from "@phosphor-icons/react/dist/csr/ArrowSquareOut";
import { taskActions, type Task } from "@/lib/task-types";
import { taskRequest } from "@/lib/task-client";
import { TaskButton, TaskConfirmation, TaskDialog, TaskError } from "./task-ui";
import styles from "./workspace.module.css";

export function TaskQuickActions({
  task,
  onUpdate,
  disabled,
}: {
  task: Task;
  onUpdate: () => void;
  disabled: boolean;
}) {
  const [pending, setPending] = useState(false),
    [confirm, setConfirm] = useState(false),
    [error, setError] = useState<string | null>(null);
  const lock = useRef(false);
  async function control(action: string) {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      await taskRequest(`/${task.id}/${action}`, {
        method: action === "queue" ? "DELETE" : "POST",
        ...(action === "queue" ? {} : { body: "{}" }),
      });
      setConfirm(false);
      onUpdate();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update task.");
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  return (
    <Tooltip.Provider delayDuration={350}>
      <div className={styles.quickActions}>
        <Tooltip.Root>
          <Tooltip.Trigger asChild>
            <Link
              href={`/tasks/${task.id}`}
              aria-label={`View task ${task.id}`}
              className={styles.quickLink}
            >
              <ArrowSquareOutIcon size={15} />
            </Link>
          </Tooltip.Trigger>
          <Tooltip.Portal>
            <Tooltip.Content className={styles.tooltip} sideOffset={6}>
              Open task
            </Tooltip.Content>
          </Tooltip.Portal>
        </Tooltip.Root>
        {taskActions(task).map((action) => {
          const label =
            action === "queue"
              ? "Cancel queued run"
              : action === "start"
                ? "Start task"
                : action === "resume"
                  ? "Resume"
                  : action === "pause"
                    ? "Pause"
                    : "Stop";
          return (
            <Tooltip.Root key={action}>
              <Tooltip.Trigger asChild>
                <TaskButton
                  aria-label={`${label} ${task.id}`}
                  disabled={pending || disabled}
                  onClick={() =>
                    action === "stop" ? setConfirm(true) : void control(action)
                  }
                >
                  {action === "pause" ? (
                    <PauseIcon size={14} />
                  ) : action === "stop" ? (
                    <StopIcon size={14} />
                  ) : action === "queue" ? (
                    <XIcon size={14} />
                  ) : (
                    <PlayIcon size={14} />
                  )}
                </TaskButton>
              </Tooltip.Trigger>
              <Tooltip.Portal>
                <Tooltip.Content className={styles.tooltip} sideOffset={6}>
                  {pending ? "Requesting…" : label}
                </Tooltip.Content>
              </Tooltip.Portal>
            </Tooltip.Root>
          );
        })}
        <TaskConfirmation
          open={confirm}
          onOpenChange={setConfirm}
          title={`Stop task #${task.id}?`}
          description="This ends the engine run. Saved findings and history remain available. A stopped task cannot be resumed."
          pending={pending}
          onConfirm={() => void control("stop")}
        >
          <TaskError message={error} />
        </TaskConfirmation>
        <TaskDialog
          open={!!error && !confirm}
          onOpenChange={(open) => {
            if (!open) setError(null);
          }}
          title="Task action could not be confirmed"
          description="Check the latest task state before retrying."
        >
          <TaskError message={error} />
          <TaskButton
            onClick={() => {
              setError(null);
              onUpdate();
            }}
          >
            Refresh task list
          </TaskButton>
        </TaskDialog>
      </div>
    </Tooltip.Provider>
  );
}
