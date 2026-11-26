"use client";

import { useRef, useState } from "react";
import { Pause, Play, Square, X } from "lucide-react";
import { toast } from "sonner";
import { Button, Confirm, Dialog, ErrorText, Field, Textarea } from "@/components/ui";
import { taskRequest } from "@/lib/task-client";
import { taskActions, type Task } from "@/lib/task-types";

const META: Record<string, { label: string; icon: typeof Play; variant: "primary" | "outline" | "danger-outline" }> = {
  start: { label: "Start task", icon: Play, variant: "primary" },
  resume: { label: "Resume", icon: Play, variant: "primary" },
  pause: { label: "Pause", icon: Pause, variant: "outline" },
  stop: { label: "Stop", icon: Square, variant: "danger-outline" },
  queue: { label: "Cancel queued run", icon: X, variant: "outline" },
};

/** Lifecycle controls for whichever actions the task's current state allows. */
export function TaskActions({
  task, onUpdate, disabled = false, compact = false,
}: {
  task: Task;
  onUpdate: () => void;
  disabled?: boolean;
  /** Icon-only buttons for table rows. */
  compact?: boolean;
}) {
  const [pending, setPending] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const lock = useRef(false);

  async function control(action: string) {
    if (lock.current) return;
    lock.current = true;
    setPending(action);
    setError(null);
    try {
      await taskRequest(`/${task.id}/${action}`, {
        method: action === "queue" ? "DELETE" : "POST",
        ...(action === "queue" ? {} : { body: JSON.stringify(action === "stop" ? { reason } : {}) }),
      });
      toast.success(`${META[action].label} · task #${task.id}`);
      setConfirm(false);
      setReason("");
      onUpdate();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not change the task state.");
    } finally {
      lock.current = false;
      setPending(null);
    }
  }

  return (
    <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
      {taskActions(task).map((action) => {
        const { label, icon: Icon, variant } = META[action];
        return (
          <Button
            key={action}
            size={compact ? "icon" : "sm"}
            variant={compact ? "ghost" : variant}
            title={label}
            aria-label={`${label} ${task.id}`}
            loading={pending === action}
            disabled={Boolean(pending) || disabled}
            onClick={() => (action === "stop" ? setConfirm(true) : void control(action))}
          >
            {pending !== action && <Icon className="h-3.5 w-3.5" />}
            {!compact && label}
          </Button>
        );
      })}
      <Confirm
        open={confirm}
        onOpenChange={setConfirm}
        title={`Stop task #${task.id}?`}
        description="This ends the engine run. Saved findings and history remain available. A stopped task cannot be resumed."
        confirmLabel="Stop task"
        pending={pending === "stop"}
        onConfirm={() => void control("stop")}
      >
        <Field label="Reason" hint="Optional">
          <Textarea rows={2} maxLength={4000} value={reason} onChange={(e) => setReason(e.target.value)} disabled={Boolean(pending)} />
        </Field>
        <ErrorText message={error} />
      </Confirm>
      <Dialog
        open={Boolean(error) && !confirm}
        onOpenChange={(open) => !open && setError(null)}
        title="Task action could not be confirmed"
        description="Check the latest task state before retrying."
      >
        <div className="space-y-3">
          <ErrorText message={error} />
          <Button
            onClick={() => {
              setError(null);
              onUpdate();
            }}
          >
            Refresh task state
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
