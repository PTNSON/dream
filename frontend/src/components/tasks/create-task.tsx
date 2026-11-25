"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { taskRequest } from "@/lib/task-client";
import { systemRequest } from "@/lib/system-client";
import type { Task } from "@/lib/task-types";
import { DashboardSearch, DashboardSelect } from "../ui/dashboard-controls";
import { TaskButton, TaskCheckbox, TaskDialog, TaskError } from "./task-ui";
import styles from "./tasks.module.css";

function matches(query: string, text: string) {
  return text.toLowerCase().includes(query.trim().toLowerCase());
}

export function CreateTask({
  open,
  onOpenChange,
  sourceTasks,
}: {
  open: boolean;
  onOpenChange: (value: boolean) => void;
  sourceTasks: Task[];
}) {
  const router = useRouter();
  const [goal, setGoal] = useState("");
  const [description, setDescription] = useState("");
  const [workers, setWorkers] = useState("1");
  const [start, setStart] = useState(false);
  const [sources, setSources] = useState<string[]>([]);
  const [taskQuery, setTaskQuery] = useState("");
  const [companies, setCompanies] = useState<{ id: string; name: string }[]>([]);
  const [companyIds, setCompanyIds] = useState<string[]>([]);
  const [companyQuery, setCompanyQuery] = useState("");
  const [seedFirstIntent, setSeedFirstIntent] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lock = useRef(false);
  useEffect(() => {
    if (open) void systemRequest<{ id: string; name: string }[]>("companies")
      .then(setCompanies).catch(() => setCompanies([]));
  }, [open]);
  const visibleTasks = useMemo(
    () => sourceTasks.filter((task) => matches(taskQuery, task.goal)),
    [sourceTasks, taskQuery],
  );
  const visibleCompanies = useMemo(
    () => companies.filter((company) => matches(companyQuery, company.name)),
    [companies, companyQuery],
  );
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (lock.current || !goal.trim()) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      const task = await taskRequest<Task>("", {
        method: "POST",
        body: JSON.stringify({
          goal: goal.trim(),
          description,
          workers: Number(workers),
          start,
          source_task_ids: sources,
          company_ids: companyIds,
          seed_first_intent: seedFirstIntent,
        }),
      });
      onOpenChange(false);
      router.push(`/tasks/${String(task.id)}`);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Could not create task.",
      );
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  return (
    <TaskDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Create task"
      description="Define the objective and scope for the agents."
      sheet
      pending={pending}
    >
      <form className={styles.form} onSubmit={submit}>
        <TaskError message={error} />
        <div className={styles.field}>
          <label htmlFor="task-description">Description</label>
          <textarea
            id="task-description"
            className={styles.textarea}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            maxLength={100000}
            rows={6}
            placeholder="Test target and background, e.g. test the example.com site"
            disabled={pending}
          />
          <span className={styles.help}>
            Targets, scope boundaries, constraints and any useful context.
            Include the allowed targets and any actions to avoid.
          </span>
        </div>
        <div className={styles.field}>
          <label htmlFor="task-goal">
            Target <span aria-hidden="true">*</span>
          </label>
          <textarea
            id="task-goal"
            className={styles.textarea}
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            required
            maxLength={100000}
            rows={3}
            placeholder="Desired result, e.g. identify and prove every exploitable vulnerability"
            disabled={pending}
          />
          <span className={styles.help}>
            The outcome the agents work towards; planning and goal assessment
            are measured against it.
          </span>
        </div>
        <div className={styles.field}>
          <span className={styles.fieldLabel}>Worker concurrency</span>
          <DashboardSelect
            label="Worker concurrency"
            value={workers}
            onValueChange={setWorkers}
            options={Array.from({ length: 32 }, (_, index) => index + 1).map(
              (n) => ({
                value: String(n),
                label: `${n} ${n === 1 ? "worker" : "workers"}`,
              }),
            )}
          />
          <span className={styles.help}>
            Maximum number of worker agents running at once for this task.
          </span>
        </div>
        <div className={styles.field}>
          <span className={styles.fieldLabel}>
            Reference tasks <span className={styles.muted}>Optional · up to 8</span>
          </span>
          <DashboardSearch
            aria-label="Search reference tasks"
            placeholder="Search task objectives"
            value={taskQuery}
            onChange={(e) => setTaskQuery(e.target.value)}
            disabled={pending}
          />
          {sourceTasks.length > 0 ? (
            <div className={styles.sourceList}>
              {visibleTasks.map((task) => (
                <TaskCheckbox
                  key={String(task.id)}
                  checked={sources.includes(String(task.id))}
                  disabled={
                    pending ||
                    (!sources.includes(String(task.id)) && sources.length >= 8)
                  }
                  onCheckedChange={(checked) =>
                    setSources((values) =>
                      checked
                        ? [...values, String(task.id)]
                        : values.filter((id) => id !== String(task.id))
                    )
                  }
                  label={task.goal}
                />
              ))}
            </div>
          ) : null}
          <span className={styles.help}>
            {sourceTasks.length > 0
              ? "Link up to 8 tasks. Their facts and findings are inherited read-only; this task writes to its own graph."
              : "No other tasks yet. Linked tasks contribute their facts and findings read-only."}
          </span>
        </div>
        <div className={styles.field}>
          <span className={styles.fieldLabel}>Companies in scope</span>
          <DashboardSearch
            aria-label="Search companies"
            placeholder="Search company name"
            value={companyQuery}
            onChange={(e) => setCompanyQuery(e.target.value)}
            disabled={pending}
          />
          {companies.length > 0 ? (
            <div className={styles.sourceList}>
              {visibleCompanies.map((company) => (
                <TaskCheckbox
                  key={company.id}
                  checked={companyIds.includes(company.id)}
                  disabled={pending}
                  onCheckedChange={(checked) =>
                    setCompanyIds((ids) =>
                      checked
                        ? [...ids, company.id]
                        : ids.filter((id) => id !== company.id)
                    )
                  }
                  label={company.name}
                />
              ))}
            </div>
          ) : null}
          <span className={styles.help}>
            {companies.length > 0
              ? "Assets and scope rules of selected companies become this task's scope context."
              : "No companies yet — create them in Assets → Companies. Their assets and scope rules then become available here."}
          </span>
        </div>
        <details className={styles.field}>
          <summary>Advanced settings</summary>
          <TaskCheckbox
            checked={seedFirstIntent}
            onCheckedChange={setSeedFirstIntent}
            disabled={pending}
            label="Dispatch first intent directly"
          />
          <span className={styles.help}>
            Starts one objective intent before the first planner round, so a
            worker begins immediately. Recommended for CTF-like targets often
            solved by one worker; when disabled, planning precedes execution.
          </span>
        </details>
        <TaskCheckbox
          checked={start}
          onCheckedChange={setStart}
          disabled={pending}
          label="Start after creating"
        />
        <div className={styles.dialogFooter}>
          <TaskButton disabled={pending} onClick={() => onOpenChange(false)}>
            Cancel
          </TaskButton>
          <TaskButton
            type="submit"
            variant="primary"
            disabled={pending || !goal.trim()}
          >
            {pending ? "Creating…" : start ? "Create & start" : "Create task"}
          </TaskButton>
        </div>
      </form>
    </TaskDialog>
  );
}
