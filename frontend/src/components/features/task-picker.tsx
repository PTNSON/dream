"use client";

import { useCallback, useEffect, useState } from "react";
import { taskRequest } from "@/lib/task-client";
import type { Task } from "@/lib/task-types";
import { DashboardSelect } from "../ui/dashboard-controls";

export function useTaskList() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await taskRequest<{
        tasks: Task[];
        has_more: boolean;
        next_after_id: string | null;
      }>("");
      setTasks([...result.tasks].reverse()); // newest first
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load tasks.");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  return { tasks, error, loading, reload: load };
}

export function TaskPicker({
  tasks,
  value,
  onChange,
  label = "Choose a task",
  emptyLabel = "Select task…",
}: {
  tasks: Task[];
  value: string | null;
  onChange: (id: string) => void;
  label?: string;
  emptyLabel?: string;
}) {
  return (
    <DashboardSelect
      label={label}
      value={value ?? ""}
      options={[
        { value: "", label: emptyLabel },
        ...tasks.map((task) => ({
          value: String(task.id),
          label: `#${task.id} — ${task.goal.slice(0, 60)}`,
        })),
      ]}
      onValueChange={(v) => onChange(v)}
    />
  );
}

export function taskOptionLabel(tasks: Task[], id: string | null) {
  const task = tasks.find((t) => String(t.id) === id);
  return task ? `#${task.id} — ${task.goal.slice(0, 80)}` : "";
}
