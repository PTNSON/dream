"use client";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { JsonView, defaultStyles } from "react-json-view-lite";
import "react-json-view-lite/dist/index.css";
import {
  Bug,
  Building2,
  Check,
  ChevronDown,
  Coins,
  Copy,
  Download,
  FileText,
  ListChecks,
  Plus,
  RefreshCw,
  Target,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { taskRequest, useTaskPages, useTaskResource } from "@/lib/task-client";
import { systemRequest } from "@/lib/system-client";
import {
  dateTime,
  runtime,
  taskState,
  taskNodeTitle,
  taskNodeSeverity,
  textContent,
  type AgentEvent,
  type Node,
  type PageInfo,
  type Session,
  type Task,
} from "@/lib/task-types";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "../ui/card";
import { Button, buttonVariants } from "../ui/button";
import { Input } from "../ui/input";
import { Progress } from "../ui/progress";
import { SeverityBadge } from "../severity-badge";
import { DashboardSelect } from "../ui/dashboard-controls";
import {
  TaskButton,
  TaskCheckbox,
  TaskDialog,
  TaskEmpty,
  TaskError,
  TaskPager,
  TaskStatus,
  TaskTable,
} from "./task-ui";
import styles from "./tasks.module.css";

export function RecordedJSON({ value }: { value: unknown }) {
  return (
    <div className={styles.json}>
      <JsonView
        data={value && typeof value === "object" ? value : { value }}
        style={{
          ...defaultStyles,
          container: styles.jsonTree,
          basicChildStyle: styles.jsonNode,
          label: styles.jsonLabel,
        }}
        shouldExpandNode={(level) => level < 2}
      />
    </div>
  );
}
export function TaskMarkdown({ value }: { value: string }) {
  return (
    <div className={styles.markdown}>
      <Markdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{ img: () => null }}
      >
        {value}
      </Markdown>
    </div>
  );
}
export function recordedText(event: AgentEvent) {
  if (event.kind === "model_error" || event.kind === "tool_error")
    return typeof event.data.message === "string" ? event.data.message : "";
  let message: unknown = event.kind === "tool_end" ? event.data.output : null;
  if (event.kind === "model_response" && Array.isArray(event.data.generations))
    message = event.data.generations[0]?.[0];
  if (typeof message === "string") return message;
  if (!message || typeof message !== "object") return "";
  const item = message as Record<string, unknown>;
  const body =
    item.data && typeof item.data === "object"
      ? (item.data as Record<string, unknown>)
      : item;
  const content = textContent(body.content ?? body.text);
  if (event.kind !== "model_response") return content;
  const calls = Array.isArray(body.tool_calls) ? body.tool_calls : [];
  const invalid = Array.isArray(body.invalid_tool_calls) ? body.invalid_tool_calls : [];
  const callName = (call: unknown) =>
    call && typeof call === "object" && "name" in call
      ? String((call as { name: unknown }).name)
      : "tool";
  const details = [
    ...(calls.length ? [`Called ${calls.map(callName).join(", ")}`] : []),
    ...(invalid.length
      ? [`Invalid tool arguments: ${invalid.map(callName).join(", ")}`]
      : []),
  ];
  return [content, ...details].filter(Boolean).join("\n\n");
}

function fmtTokens(n: number): string {
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1) + "M";
  if (n >= 1000) return (n / 1000).toFixed(n >= 10000 ? 0 : 1) + "k";
  return String(n);
}

function cacheHitRate(cacheRead: number, input: number): string {
  if (input <= 0) return "—";
  return Math.round((cacheRead / input) * 100) + "%";
}

type IntentNode = {
  id: string;
  state: string;
  label: string;
  blocked_reason?: string | null;
};
type IntentPage = { nodes: IntentNode[] };
type CoveragePage = {
  coverage?: { in_scope: number; tested: number; pct: number };
};

export function TaskOverview({ task }: { task: Task }) {
  const id = String(task.id);
  const summary = useTaskResource<Task>(`/${id}/summary`);
  const [cursors, setCursors] = useState(["0"]);
  const goalPage = useTaskResource<PageInfo & { nodes: Node[] }>(
    `/${id}/nodes?kind=goal&limit=100&after_id=${cursors[cursors.length - 1]}`,
  );
  const goals = {
    ...goalPage,
    rows: goalPage.data?.nodes ?? [],
    more: goalPage.data?.has_more ?? false,
  };
  const intents = useTaskResource<IntentPage>(
    `/${id}/graph?kind=intent&node_limit=500&edge_limit=1`,
  );
  const coveragePage = useTaskResource<CoveragePage>(
    `/${id}/asset-graph?node_limit=1&edge_limit=1`,
  );
  const recentFindings = useTaskResource<PageInfo & { nodes: Node[] }>(
    `/${id}/nodes?kind=finding&limit=6&latest=true`,
  );
  const intentRows = intents.data?.nodes ?? [];
  const running = intentRows.filter((i) => i.state === "running");
  const open = intentRows.filter((i) => i.state === "open");
  const blocked = intentRows.filter((i) => i.state === "blocked");
  const goalsTotal = summary.data?.goals_total ?? task.goals_total ?? 0;
  const goalsMet = summary.data?.goals_met ?? task.goals_met ?? 0;
  const goalsPct = goalsTotal ? Math.round((goalsMet / goalsTotal) * 100) : 0;
  const usage = summary.data?.usage ?? task.usage ?? null;
  const coverage = coveragePage.data?.coverage;
  const findings = recentFindings.data?.nodes ?? [];
  return (
    <div className="flex flex-col gap-4">
      <Card className="shadow-none">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base font-medium leading-snug">
            <Target className="size-4 text-primary" /> Objective
          </CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <div className="text-xs font-medium text-muted-foreground">Instructions</div>
            <p className="whitespace-pre-wrap break-words text-sm">{task.description?.trim() || "—"}</p>
          </div>
          <div className="flex flex-col gap-1.5">
            <div className="text-xs font-medium text-muted-foreground">Goal</div>
            <p className="whitespace-pre-wrap break-words text-sm">{task.goal?.trim() || "—"}</p>
          </div>
          {Boolean(task.source_task_ids?.length) && (
            <div className="flex flex-col gap-1.5 sm:col-span-2">
              <div className="text-xs font-medium text-muted-foreground">Reference tasks</div>
              <p className="text-sm">{task.source_task_ids?.map((source) => "#" + source).join(", ")}</p>
            </div>
          )}
        </CardContent>
      </Card>
      <Card className="shadow-none">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base font-medium leading-snug">
            <ListChecks className="size-4 text-primary" /> Goals
            <span className="text-xs font-normal text-muted-foreground">
              {goalsMet}/{goalsTotal} met
            </span>
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <TaskError message={goals.error} />
          {goals.rows.length ? (
            <div className="flex flex-col gap-1.5">
              {goals.rows.map((node) => (
                <div
                  key={node.id}
                  className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm"
                >
                  <TaskStatus value={node.state} />
                  <span className="min-w-0 flex-1 break-words">{taskNodeTitle(node)}</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              {goals.loading
                ? "Loading goals…"
                : goals.error
                  ? "Goals unavailable."
                  : "Goals appear here after the agent creates its plan."}
            </p>
          )}
          <TaskPager
            more={goals.more}
            loading={goals.loading}
            canPrevious={cursors.length > 1}
            onPrevious={() => setCursors((c) => c.slice(0, -1))}
            onNext={() => {
              if (goals.data?.next_after_id)
                setCursors((c) => [...c, goals.data!.next_after_id!]);
            }}
          />
        </CardContent>
      </Card>
      <TaskScopePanel id={id} />
      {coverage && coverage.in_scope > 0 && (
        <Card className="shadow-none">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base font-medium leading-snug">
              <Target className="size-4 text-emerald-500" /> Coverage
              <span className="text-xs font-normal text-muted-foreground">in-scope assets</span>
            </CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <div className="flex items-baseline gap-3">
              <span className="text-2xl font-semibold tabular-nums">
                {Math.round(coverage.pct)}%
              </span>
              <span className="text-sm text-muted-foreground">
                tested {coverage.tested} of {coverage.in_scope}
              </span>
            </div>
            <Progress value={coverage.pct} />
          </CardContent>
        </Card>
      )}
      <Card className="shadow-none">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base font-medium leading-snug">
            <Coins className="size-4 text-amber-500" /> Tokens
            <span className="text-xs font-normal text-muted-foreground">
              {usage ? `${usage.measured_calls} measured calls` : ""}
            </span>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {usage ? (
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm">
              <span className="tabular-nums">
                <span className="text-muted-foreground">Input </span>
                <span className="font-semibold">{fmtTokens(usage.input_tokens)}</span>
              </span>
              <span className="tabular-nums">
                <span className="text-muted-foreground">Output </span>
                <span className="font-semibold">{fmtTokens(usage.output_tokens)}</span>
              </span>
              <span className="tabular-nums">
                <span className="text-muted-foreground">Cache read </span>
                <span className="font-semibold">{fmtTokens(usage.cache_read_tokens)}</span>
              </span>
              <span className="tabular-nums">
                <span className="text-muted-foreground">Cache hit </span>
                <span className="font-semibold text-emerald-500">
                  {cacheHitRate(usage.cache_read_tokens, usage.input_tokens)}
                </span>
              </span>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">No token usage recorded yet.</p>
          )}
        </CardContent>
      </Card>
      <Card className="shadow-none">
        <CardHeader>
          <CardTitle className="text-base font-medium leading-snug">Execution</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <TaskError message={summary.error ?? task.error ?? null} />
          <div className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-4">
            <div><p className="mb-1 text-xs text-muted-foreground">Status</p><TaskStatus value={taskState(task)} /></div>
            <div><p className="mb-1 text-xs text-muted-foreground">Workers</p>{summary.data?.running_workers ?? task.running_workers ?? 0} active{task.workers ? " / " + task.workers + " slots" : ""}</div>
            <div><p className="mb-1 text-xs text-muted-foreground">Runtime</p>{runtime(task.started_at, task.ended_at)}</div>
            <div><p className="mb-1 text-xs text-muted-foreground">Goals {goalsMet}/{goalsTotal}</p><Progress className="mt-2" value={goalsPct} /></div>
          </div>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-3 border-t pt-3 sm:grid-cols-4">
            {([
              ["Engine checkpoint", task.phase ?? "Not initialized"],
              ["Run state", task.run_state ?? "—"],
              ["Run mode", task.mode ?? "—"],
              ["Queue position", task.queue_position ?? "—"],
              ["Created", dateTime(task.created_at)],
              ["Started", dateTime(task.started_at)],
              ["Ended", dateTime(task.ended_at)],
              ["Deadline", dateTime(task.deadline_at)],
              ["Last activity", dateTime(summary.data?.recent_activity)],
            ] as [string, ReactNode][]).map(([label, value]) => (
              <div key={label}><dt className="text-xs text-muted-foreground">{label}</dt><dd className="text-sm">{value}</dd></div>
            ))}
          </dl>
          {task.control_reason && <p className="text-xs text-muted-foreground">Control reason: {task.control_reason}</p>}
        </CardContent>
      </Card>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="shadow-none">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-sm font-medium">
              <Target className="size-4" /> Running
            </CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {running.slice(0, 6).map((i) => (
              <div key={i.id} className="flex items-center gap-2 text-sm">
                <TaskStatus value={i.state} />
                <span className="min-w-0 flex-1 truncate" title={i.label}>{i.label}</span>
              </div>
            ))}
            {!running.length && (
              <p className="text-sm text-muted-foreground">No intents running.</p>
            )}
          </CardContent>
        </Card>
        <Card className="shadow-none">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-sm font-medium">
              <TriangleAlert className="size-4 text-amber-500" /> Work set
            </CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-3 text-sm">
            <div>
              <div className="text-2xl font-semibold tabular-nums text-red-600">
                {summary.data?.findings ?? 0}
              </div>
              <div className="text-xs text-muted-foreground">Findings</div>
            </div>
            <div>
              <div className="text-2xl font-semibold tabular-nums text-blue-600">
                {running.length}
              </div>
              <div className="text-xs text-muted-foreground">Running</div>
            </div>
            <div>
              <div className="text-2xl font-semibold tabular-nums">{open.length}</div>
              <div className="text-xs text-muted-foreground">Open</div>
            </div>
            <div>
              <div className="text-2xl font-semibold tabular-nums text-red-600">
                {blocked.length}
              </div>
              <div className="text-xs text-muted-foreground">Blocked</div>
            </div>
          </CardContent>
        </Card>
        <Card className="shadow-none">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-sm font-medium">
              <Bug className="size-4 text-red-500" /> Findings
            </CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {findings.slice(0, 6).map((node) => (
              <div key={node.id} className="flex items-center gap-2 text-sm">
                <SeverityBadge severity={taskNodeSeverity(node)} />
                <span className="min-w-0 flex-1 truncate" title={taskNodeTitle(node)}>
                  {taskNodeTitle(node)}
                </span>
              </div>
            ))}
            {!findings.length && (
              <p className="text-sm text-muted-foreground">No findings recorded.</p>
            )}
          </CardContent>
        </Card>
      </div>
      {blocked.length > 0 && (
        <Card className="border-red-500/30">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-sm font-medium">
              <TriangleAlert className="size-4 text-red-500" /> Blocked intents
              <span className="text-xs font-normal text-muted-foreground">
                {blocked.length} waiting
              </span>
            </CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {blocked.slice(0, 20).map((i) => (
              <div key={i.id} className="flex items-center gap-2 text-sm">
                <TaskStatus value={i.state} />
                <span className="min-w-0 flex-1 truncate" title={i.label}>{i.label}</span>
                {i.blocked_reason && (
                  <span
                    className="max-w-[220px] shrink-0 truncate text-xs text-muted-foreground"
                    title={i.blocked_reason}
                  >
                    {i.blocked_reason}
                  </span>
                )}
              </div>
            ))}
            {blocked.length > 20 && (
              <p className="text-xs text-muted-foreground">
                …and {blocked.length - 20} more
              </p>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

type TaskScopeRow = {
  id: string; kind: string; value: string | null; source: string | null;
  company_id: string | null; company_name: string | null;
  inherited: boolean; exploration_id: string;
};

function TaskScopePanel({ id }: { id: string }) {
  const resource = useTaskResource<TaskScopeRow[]>(`/${id}/scope`, 0);
  const [kind, setKind] = useState("url");
  const [value, setValue] = useState("");
  const [companyId, setCompanyId] = useState("none");
  const [companies, setCompanies] = useState<{ id: string; name: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    void systemRequest<{ id: string; name: string }[]>("companies").then(setCompanies).catch(() => setCompanies([]));
  }, []);
  async function change(path: string, method: "POST" | "DELETE", body?: unknown) {
    setBusy(true); setError(null);
    try {
      await taskRequest(`/${id}/${path}`, { method,
        body: body === undefined ? undefined : JSON.stringify(body) });
      resource.reload();
      setValue("");
    } catch (cause) { setError((cause as Error).message); }
    finally { setBusy(false); }
  }
  const rows = resource.data ?? [];
  return (
    <Card className="shadow-none">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base font-medium leading-snug">
          Test scope
          <span className="text-xs font-normal text-muted-foreground">
            {rows.length} rows · inherited rows are read only
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <TaskError message={error ?? resource.error} />
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (!busy && value.trim()) void change("scope", "POST", { kind, value: value.trim() });
          }}
        >
          <DashboardSelect
            label="Scope type"
            value={kind}
            onValueChange={setKind}
            options={["url", "host_port", "root_domain", "subdomain", "ip", "cidr"].map((item) => ({
              value: item,
              label: item.replaceAll("_", " "),
            }))}
          />
          <Input
            className="h-7 min-w-48 flex-1 text-sm"
            aria-label="Scope value"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            placeholder="https://example.test"
            disabled={busy}
          />
          <Button size="sm" variant="outline" type="submit" disabled={busy || !value.trim()}>
            <Plus className="size-3.5" /> Add scope
          </Button>
        </form>
        {rows.length ? (
          <div className="flex flex-col gap-1.5">
            {rows.map((row) => (
              <div
                key={`${row.exploration_id}:${row.id}`}
                className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm"
              >
                <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                  {row.kind.replaceAll("_", " ")}
                </span>
                <span className="min-w-0 flex-1 truncate font-mono text-xs" title={row.value ?? undefined}>
                  {row.kind === "company"
                    ? row.company_name ?? `Company #${row.company_id}`
                    : row.value}
                </span>
                <span className="shrink-0 text-xs text-muted-foreground">
                  {row.inherited ? `From task #${row.exploration_id}` : row.source ?? ""}
                </span>
                {row.inherited ? (
                  <span className="shrink-0 text-xs text-muted-foreground">Read only</span>
                ) : (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-6 shrink-0 px-1.5"
                    disabled={busy || row.source !== "manual"}
                    aria-label="Remove scope row"
                    onClick={() => void change(`scope/${row.id}`, "DELETE")}
                  >
                    <Trash2 className="size-3.5 text-red-500" />
                  </Button>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">No scope rows registered.</p>
        )}
        {companies.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-muted-foreground">Link company</span>
            <DashboardSelect
              label="Company"
              value={companyId}
              onValueChange={setCompanyId}
              options={[
                { value: "none", label: "Select company" },
                ...companies.map((company) => ({ value: company.id, label: company.name })),
              ]}
            />
            <Button
              size="sm"
              variant="outline"
              disabled={busy || companyId === "none"}
              onClick={() => void change("companies", "POST", { company_id: companyId })}
            >
              <Building2 className="size-3.5" /> Link
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function TaskActivity({
  id,
  session,
}: {
  id: string;
  session?: Session;
}) {
  const path = session
    ? `/${id}/sessions/${session.id}/events?limit=100`
    : `/${id}/history?limit=100`;
  const events = useTaskPages<AgentEvent>(path, "events");
  const [kind, setKind] = useState("all");
  const [selected, setSelected] = useState<AgentEvent | null>(null);
  const [follow, setFollow] = useState(true);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (follow && list.current)
      list.current.scrollTop = list.current.scrollHeight;
  }, [events.rows.length, kind, follow]);
  const visible = events.rows.filter(
    (event) =>
      kind === "all" ||
      (kind === "tool"
        ? event.kind.startsWith("tool_")
        : kind === "model"
          ? event.kind.startsWith("model_")
          : event.kind.includes("error")),
  );
  return (
    <Card className={styles.card}>
      <div className={styles.toolbar}>
        <div>
          <strong>
            {session
              ? `${session.agent} · Session #${session.id}`
              : "Agent activity"}
          </strong>
          <DashboardSelect
            label="Event type"
            value={kind}
            onValueChange={setKind}
            options={[
              { value: "all", label: "All events" },
              { value: "model", label: "Model calls" },
              { value: "tool", label: "Tool calls" },
              { value: "error", label: "Errors" },
            ]}
          />
        </div>
        <div>
          <TaskCheckbox
            checked={follow}
            onCheckedChange={setFollow}
            label="Follow latest"
          />
          <span className={styles.muted}>
            {events.rows.length} loaded ·{" "}
            {events.more ? "More history available" : "Updates every 5s"}
          </span>
        </div>
      </div>
      <TaskError message={events.error} />
      <div className={styles.eventList} ref={list}>
        {visible.map((event) => (
          <div className={styles.item} key={event.id}>
            <div>
              <div className={styles.eventLabel}>
                <TaskStatus value={event.kind} />
                <strong>
                  {event.tool_name ??
                    event.name ??
                    event.agent ??
                    session?.agent ??
                    "Agent"}
                </strong>
              </div>
              <span className={styles.meta}>
                Session #{event.session_id} · Event #{event.id}
              </span>
            </div>
            <time>{dateTime(event.created_at)}</time>
            <TaskButton onClick={() => setSelected(event)}>
              View record
            </TaskButton>
          </div>
        ))}
      </div>
      {!visible.length && (
        <TaskEmpty
          title={
            events.loading
              ? "Loading activity…"
              : events.error
                ? "Activity unavailable"
                : "No matching activity"
          }
        >
          Recorded model and tool events will appear here.
        </TaskEmpty>
      )}
      {events.more && (
        <TaskPager more loading={events.loading} onNext={events.loadMore} />
      )}
      <TaskDialog
        open={Boolean(selected)}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
        title={
          selected
            ? `${selected.tool_name ?? selected.name ?? selected.kind} · #${selected.id}`
            : "Event record"
        }
        description="Original recorded data for this model or tool event."
        sheet
      >
        {selected && (
          <>
            <p className={styles.help}>
              {dateTime(selected.created_at)} · Session #{selected.session_id}
            </p>
            {recordedText(selected) && (
              <div className={styles.sectionBody}>
                <h3>Recorded output</h3>
                <TaskMarkdown value={recordedText(selected)} />
              </div>
            )}
            <RecordedJSON value={selected.data} />
          </>
        )}
      </TaskDialog>
    </Card>
  );
}

export function TaskSessions({ id }: { id: string }) {
  const [cursors, setCursors] = useState(["0"]);
  const [selected, setSelected] = useState<Session | null>(null);
  const data = useTaskResource<PageInfo & { sessions: Session[] }>(
    `/${id}/sessions?limit=25&after_id=${cursors[cursors.length - 1]}`,
  );
  const columns = useMemo<ColumnDef<Session>[]>(
    () => [
      {
        accessorKey: "agent",
        header: "Agent",
        cell: ({ row }) => (
          <>
            <strong>{row.original.agent}</strong>
            <span className={styles.meta}>
              Session #{row.original.id} · {row.original.phase}
            </span>
          </>
        ),
      },
      {
        accessorKey: "state",
        header: "Status",
        cell: ({ row }) => <TaskStatus value={row.original.state} />,
      },
      {
        accessorKey: "log_complete",
        header: "Recording",
        cell: ({ row }) =>
          row.original.log_complete
            ? "Complete"
            : row.original.state === "running"
              ? "Recording"
              : "Incomplete",
      },
      {
        accessorKey: "created_at",
        header: "Started",
        cell: ({ row }) => dateTime(row.original.created_at),
      },
      {
        id: "view",
        header: "",
        enableSorting: false,
        cell: ({ row }) => (
          <TaskButton onClick={() => setSelected(row.original)}>
            View events
          </TaskButton>
        ),
      },
    ],
    [],
  );
  return (
    <>
      <Card className={styles.card}>
        <div className={styles.toolbar}>
          <strong>Agent sessions</strong>
          <span className={styles.muted}>
            Recorded runs of Goals, Planner, Worker and other agents
          </span>
        </div>
        <TaskError message={data.error} />
        <TaskTable
          label="Agent sessions"
          rows={data.data?.sessions ?? []}
          columns={columns}
        />
        {!data.data?.sessions.length && (
          <TaskEmpty
            title={data.loading ? "Loading sessions…" : "No sessions available"}
          />
        )}
        <TaskPager
          more={Boolean(data.data?.has_more)}
          loading={data.loading}
          canPrevious={cursors.length > 1}
          onPrevious={() => setCursors((c) => c.slice(0, -1))}
          onNext={() => {
            if (data.data?.next_after_id)
              setCursors((c) => [...c, data.data!.next_after_id!]);
          }}
        />
      </Card>
      <TaskDialog
        open={Boolean(selected)}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
        title="Session events"
        description="Inspect model requests, responses and tool execution records."
        sheet
      >
        {selected && (
          <TaskActivity key={selected.id} id={id} session={selected} />
        )}
      </TaskDialog>
    </>
  );
}

type Evidence = {
  id: string;
  position: number;
  source_kind: string;
  source_id: string;
  role: string;
  note: string;
  summary: Record<string, unknown>;
};
function FindingDetail({ id, node }: { id: string; node: Node }) {
  const detail = useTaskResource<Node>(`/${id}/nodes/${node.id}`, 0);
  const payload = detail.data?.payload ?? node.payload ?? {};
  const [position, setPosition] = useState(-1);
  const [binding, setBinding] = useState<string | null>(null);
  const data = useTaskResource<{
    bindings: Evidence[];
    has_more: boolean;
    next_after_position: number | null;
    report_status?: string;
  }>(
    `/${id}/findings/${node.id}/evidence?limit=25&after_position=${position}`,
    0,
  );
  const content = useTaskResource<unknown>(
    binding ? `/${id}/findings/${node.id}/evidence/${binding}` : null,
    0,
  );
  return (
    <div className={styles.stack}>
      <TaskMarkdown
        value={String(payload.detail ?? payload.description ?? "")}
      />
      <div>
        <h3>Recorded finding</h3>
        <TaskError message={detail.error} />
        {detail.loading ? (
          <p className={styles.help}>Loading finding record…</p>
        ) : (
          <RecordedJSON value={payload} />
        )}
      </div>
      <div>
        <h3>Bound evidence</h3>
        <TaskError message={data.error} />
        {data.data?.report_status && (
          <p className={styles.help}>Report: {data.data.report_status}</p>
        )}
        {data.data?.bindings.map((item) => (
          <div className={styles.item} key={item.id}>
            <div>
              <strong>
                {item.source_kind} #{item.source_id} · {item.role}
              </strong>
              <p>{item.note || JSON.stringify(item.summary)}</p>
            </div>
            <TaskButton onClick={() => setBinding(item.id)}>Inspect</TaskButton>
          </div>
        ))}
        {!data.data?.bindings.length && (
          <p className={styles.help}>
            {data.loading
              ? "Loading evidence…"
              : "No bound evidence on this page."}
          </p>
        )}
        {data.data?.has_more && (
          <TaskPager
            more
            loading={data.loading}
            onNext={() => setPosition(data.data!.next_after_position!)}
          />
        )}
        <TaskError message={content.error} />
        {Boolean(content.data) && <RecordedJSON value={content.data} />}
      </div>
    </div>
  );
}

export function TaskFindings({ id }: { id: string }) {
  const [cursors, setCursors] = useState(["0"]);
  const page = useTaskResource<PageInfo & { nodes: Node[] }>(
    `/${id}/nodes?kind=finding&limit=100&after_id=${cursors[cursors.length - 1]}`,
  );
  const sortedRows = useMemo(() => {
    const rank = (node: Node) => {
      const order: Record<string, number> = {
        critical: 0,
        high: 1,
        medium: 2,
        low: 3,
        info: 4,
      };
      return order[taskNodeSeverity(node).toLowerCase()] ?? 5;
    };
    return [...(page.data?.nodes ?? [])].sort(
      (a, b) => rank(a) - rank(b) || Number(b.id) - Number(a.id),
    );
  }, [page.data?.nodes]);
  const nodes = {
    ...page,
    rows: sortedRows,
    more: page.data?.has_more ?? false,
  };
  const [selected, setSelected] = useState<Node | null>(null);
  return (
    <Card className={styles.card}>
      <div className={styles.toolbar}>
        <strong>Findings</strong>
        <span className={styles.muted}>
          {nodes.rows.length} on this page · Includes unconfirmed findings
        </span>
      </div>
      <TaskError message={nodes.error} />
      {nodes.rows.map((node) => (
        <div className={styles.item} key={node.id}>
          <SeverityBadge severity={taskNodeSeverity(node)} />
          <div>
            <strong>{taskNodeTitle(node)}</strong>
            <span className={styles.meta}>
              #{node.id} · {node.state}
            </span>
          </div>
          <TaskButton onClick={() => setSelected(node)}>
            View evidence
          </TaskButton>
        </div>
      ))}
      {!nodes.rows.length && (
        <TaskEmpty
          title={
            nodes.loading
              ? "Loading findings…"
              : nodes.error
                ? "Findings unavailable"
                : "No findings recorded"
          }
        >
          Findings and their bound evidence appear here as agents investigate.
        </TaskEmpty>
      )}
      <TaskPager
        more={nodes.more}
        loading={nodes.loading}
        canPrevious={cursors.length > 1}
        onPrevious={() => setCursors((c) => c.slice(0, -1))}
        onNext={() => {
          if (nodes.data?.next_after_id)
            setCursors((c) => [...c, nodes.data!.next_after_id!]);
        }}
      />
      <TaskDialog
        open={Boolean(selected)}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
        title={selected ? taskNodeTitle(selected) : "Finding"}
        description="Review the result, its confirmation state and saved evidence."
        sheet
      >
        {selected && (
          <FindingDetail key={selected.id} id={id} node={selected} />
        )}
      </TaskDialog>
    </Card>
  );
}

export function TaskReport({ id }: { id: string }) {
  const report = useTaskResource<string>(`/${id}/report?format=summary`, 0);
  const [copied, setCopied] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<{ id: string; state: string } | null>(null);
  const key = useRef<string | null>(null);
  const lock = useRef(false);
  const status = useTaskResource<{ id: string; state: string; error?: string }>(job ? `/${id}/jobs/${job.id}` : null);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1500);
    return () => window.clearTimeout(timer);
  }, [copied]);
  async function copySummary() {
    if (!report.data) return;
    setError(null);
    try {
      await navigator.clipboard.writeText(report.data);
    } catch {
      const previousFocus = document.activeElement;
      const text = document.createElement("textarea");
      text.value = report.data;
      text.readOnly = true;
      text.style.cssText = "position:fixed;left:0;top:0;opacity:0;pointer-events:none";
      document.body.append(text);
      text.select();
      let copied = false;
      try {
        copied = document.execCommand("copy");
      } catch {
        copied = false;
      } finally {
        text.remove();
        if (previousFocus instanceof HTMLElement) previousFocus.focus();
      }
      if (!copied) {
        setError("Could not copy the report. Use Download summary to save a copy.");
        return;
      }
    }
    setCopied(true);
  }
  async function generate() {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    key.current ??= crypto.randomUUID();
    try {
      const result = await taskRequest<{ id: string; state: string }>(
        `/${id}/report-jobs`,
        { method: "POST", body: JSON.stringify({ request_key: key.current }) },
      );
      setJob(result);
      key.current = null;
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Could not request a report.",
      );
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  const active =
    job && ["queued", "running"].includes(status.data?.state ?? job.state);
  return (
    <Card className="min-w-0 shadow-none">
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0">
        <CardTitle className="flex items-center gap-2 text-sm font-medium"><FileText className="size-4" /> Task report</CardTitle>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="outline" onClick={report.reload} disabled={report.loading}><RefreshCw /> Refresh</Button>
          <a
            className={buttonVariants({ variant: "outline", size: "sm" })}
            href={`/api/tasks/${id}/report?format=summary&download=true`}
          >
            <Download /> Download summary
          </a>
          <Button size="sm" onClick={() => void copySummary()} disabled={!report.data}>
            {copied ? <Check /> : <Copy />} {copied ? "Copied" : "Copy summary"}
          </Button>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <TaskError message={report.error} />
        <TaskError message={error} />
        {report.data ? (
          <div tabIndex={0} role="region" aria-label="Report preview" className={`${styles.reportPreview} max-h-[60dvh] overflow-auto rounded-lg border bg-muted/20 p-4 sm:p-5`}>
            <TaskMarkdown value={report.data} />
          </div>
        ) : (
          <TaskEmpty title={report.loading ? "Loading report…" : "No report available"} />
        )}
        <details className="group rounded-lg border px-3 py-2 text-sm">
          <summary className="flex w-fit cursor-pointer list-none items-center gap-1.5 text-muted-foreground hover:text-foreground [&::-webkit-details-marker]:hidden">
            <ChevronDown className="size-3.5 transition-transform group-open:rotate-180" /> Detailed report and exports
          </summary>
          <div className="mt-3 flex flex-wrap gap-2">
            <a className={buttonVariants({ variant: "outline", size: "sm" })} href={`/api/tasks/${id}/report?format=md&download=true`}>
              <Download /> Full Markdown
            </a>
            <a className={buttonVariants({ variant: "outline", size: "sm" })} href={`/api/tasks/${id}/report?format=json&download=true`}>
              <Download /> Full JSON
            </a>
            <Button size="sm" variant="outline" disabled={pending || Boolean(active)} onClick={() => void generate()}>
              {pending ? "Requesting…" : active ? "Generating detailed reports…" : "Generate detailed reports"}
            </Button>
          </div>
          <TaskError message={status.error} />
          {job && <p className="mt-2 text-xs text-muted-foreground" aria-live="polite">
            Report job #{job.id} · {status.data?.state ?? job.state}{status.data?.error ? ` · ${status.data.error}` : ""}
          </p>}
        </details>
      </CardContent>
    </Card>
  );
}
