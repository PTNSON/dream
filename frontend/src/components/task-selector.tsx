"use client";

import type { TaskSummary } from "@/lib/types";
import { ChevronDown } from "lucide-react";

export function TaskSelector({
  tasks,
  current,
  onChange,
  disabled,
}: {
  tasks: TaskSummary[];
  current: number;
  onChange: (id: number) => void;
  disabled?: boolean;
}) {
  if (tasks.length === 0) return null;

  return (
    <div className="relative inline-flex items-center">
      <select
        value={current}
        disabled={disabled}
        onChange={(e) => onChange(Number(e.target.value))}
        className="appearance-none rounded-md border border-border bg-card py-1.5 pl-3 pr-8 text-sm text-foreground outline-none transition-colors hover:bg-muted focus:ring-1 focus:ring-ring disabled:opacity-60"
        aria-label="Select task"
      >
        {tasks.map((t) => (
          <option key={t.id} value={t.id}>
            Task #{t.id} — {t.findings} findings ({t.status})
          </option>
        ))}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2 h-4 w-4 text-muted-foreground" />
    </div>
  );
}
