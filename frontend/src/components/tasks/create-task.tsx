"use client";

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { Search } from "lucide-react";
import { Button, Checkbox, Dialog, ErrorText, Field, Select, Textarea } from "@/components/ui";
import { taskRequest } from "@/lib/task-client";
import { systemRequest } from "@/lib/system-client";
import type { Task } from "@/lib/task-types";

type Company = { id: string; name: string };

function PickList<T>({
  items, selected, label, max, onToggle, placeholder, empty,
}: {
  items: T[];
  selected: string[];
  label: (item: T) => string;
  max?: number;
  onToggle: (id: string, checked: boolean) => void;
  placeholder: string;
  empty: string;
}) {
  const [query, setQuery] = useState("");
  const visible = useMemo(
    () => items.filter((item) => label(item).toLowerCase().includes(query.trim().toLowerCase())),
    [items, query, label],
  );
  if (!items.length) return <p className="rounded-md border border-dashed border-border px-3 py-2 text-xs text-muted-foreground">{empty}</p>;
  return (
    <div className="overflow-hidden rounded-md border border-border">
      <div className="relative border-b border-border">
        <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={placeholder}
          className="h-9 w-full bg-transparent pl-8 pr-3 text-sm focus:outline-none"
        />
      </div>
      <div className="max-h-40 space-y-1 overflow-y-auto p-2">
        {visible.map((item) => {
          const id = String((item as { id: string | number }).id);
          const on = selected.includes(id);
          return (
            <Checkbox
              key={id}
              className="flex w-full"
              checked={on}
              disabled={!on && max !== undefined && selected.length >= max}
              onChange={(checked) => onToggle(id, checked)}
              label={<span className="line-clamp-1">{label(item)}</span>}
            />
          );
        })}
        {!visible.length && <p className="px-1 text-xs text-muted-foreground">No matches.</p>}
      </div>
    </div>
  );
}

export function CreateTask({
  open, onOpenChange, sourceTasks,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  sourceTasks: Task[];
}) {
  const router = useRouter();
  const [goal, setGoal] = useState("");
  const [description, setDescription] = useState("");
  const [workers, setWorkers] = useState("1");
  const [start, setStart] = useState(false);
  const [sources, setSources] = useState<string[]>([]);
  const [assetMode, setAssetMode] = useState<"fresh" | "reuse">("fresh");
  const [companies, setCompanies] = useState<Company[]>([]);
  const [companyIds, setCompanyIds] = useState<string[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lock = useRef(false);

  useEffect(() => {
    if (open) void systemRequest<Company[]>("companies").then(setCompanies).catch(() => setCompanies([]));
  }, [open]);

  const toggle = (set: typeof setSources) => (id: string, checked: boolean) =>
    set((values) => (checked ? [...values, id] : values.filter((v) => v !== id)));

  async function submit(event: FormEvent) {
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
          asset_mode: assetMode,
          company_ids: assetMode === "reuse" ? companyIds : [],
        }),
      });
      onOpenChange(false);
      router.push(`/tasks/${String(task.id)}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not create task.");
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => !pending && onOpenChange(v)}
      size="md"
      title="Create task"
      description="Define the objective and scope for the agents. Only point Dream at targets you are authorized to test."
    >
      <form onSubmit={submit} className="space-y-5">
        <ErrorText message={error} />
        <Field label={<>Goal <span className="text-danger">*</span></>} help="The outcome the agents work towards; planning and goal assessment are measured against it.">
          <Textarea
            required
            rows={3}
            maxLength={100000}
            value={goal}
            disabled={pending}
            onChange={(e) => setGoal(e.target.value)}
            placeholder="Desired result, e.g. identify and prove every exploitable vulnerability"
          />
        </Field>
        <Field label="Description" help="Targets, scope boundaries, constraints and any useful context. Include the allowed targets and any actions to avoid.">
          <Textarea
            rows={6}
            maxLength={100000}
            value={description}
            disabled={pending}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Test target and background, e.g. test the example.com site"
          />
        </Field>
        <Field label="Worker concurrency" help="Maximum number of worker agents running at once for this task.">
          <Select
            value={workers}
            onChange={(e) => setWorkers(e.target.value)}
            disabled={pending}
            options={Array.from({ length: 10 }, (_, i) => ({ value: String(i + 1), label: `${i + 1} ${i ? "workers" : "worker"}` }))}
          />
        </Field>
        <Field
          label="Reference tasks"
          hint={`Optional · ${sources.length}/8 selected`}
          help="Linked tasks contribute their facts and findings read-only; this task writes to its own graph."
        >
          <PickList
            items={sourceTasks}
            selected={sources}
            max={8}
            label={(t) => `#${t.id} · ${t.goal}`}
            onToggle={toggle(setSources)}
            placeholder="Search task objectives"
            empty="No other tasks yet."
          />
        </Field>
        <Field
          label="Asset discovery mode"
          help={
            assetMode === "fresh"
              ? "Start with an empty Asset graph and discover endpoints from scratch. Still deduplicates into the global Assets inventory."
              : "Preload previously discovered endpoints matching this task's scope or selected companies as Untested."
          }
        >
          <Select
            value={assetMode}
            onChange={(e) => setAssetMode(e.target.value as "fresh" | "reuse")}
            disabled={pending}
            options={[
              { value: "fresh", label: "Fresh discovery (empty Asset graph, discover from scratch)" },
              { value: "reuse", label: "Reuse known assets (preload from ASM / Companies)" },
            ]}
          />
        </Field>
        {assetMode === "reuse" && (
          <Field
            label="Companies in scope"
            hint={companyIds.length ? `${companyIds.length} selected` : "Optional"}
            help="Assets and scope rules of selected companies are preloaded into this task's scope."
          >
            <PickList
              items={companies}
              selected={companyIds}
              label={(c) => c.name}
              onToggle={toggle(setCompanyIds)}
              placeholder="Search company name"
              empty="No companies yet — create them in Assets → Companies."
            />
          </Field>
        )}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
          <Checkbox checked={start} onChange={setStart} disabled={pending} label="Start after creating" />
          <div className="flex gap-2">
            <Button disabled={pending} onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={pending} disabled={!goal.trim()}>
              {start ? "Create & start" : "Create task"}
            </Button>
          </div>
        </div>
      </form>
    </Dialog>
  );
}
