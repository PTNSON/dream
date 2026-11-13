"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { JsonView, defaultStyles } from "react-json-view-lite";
import "react-json-view-lite/dist/index.css";
import { taskRequest, useTaskPages, useTaskResource } from "@/lib/task-client";
import {
  dateTime,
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
import { Card } from "../ui/card";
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

export function TaskOverview({ task }: { task: Task }) {
  const id = String(task.id);
  const [cursors, setCursors] = useState(["0"]);
  const goalPage = useTaskResource<PageInfo & { nodes: Node[] }>(
    `/${id}/nodes?kind=goal&limit=100&after_id=${cursors[cursors.length - 1]}`,
  );
  const goals = {
    ...goalPage,
    rows: goalPage.data?.nodes ?? [],
    more: goalPage.data?.has_more ?? false,
  };
  const met = goals.rows.filter((node) => node.state === "met").length;
  return (
    <div className={styles.overviewGrid}>
      <div className={styles.stack}>
        <Card className={styles.card}>
          <div className={styles.sectionHeader}>
            <h2>Objective & scope</h2>
          </div>
          <div className={styles.sectionBody}>
            <h3>Objective</h3>
            <p>{task.goal}</p>
            <h3>Scope and instructions</h3>
            <p>{task.description || "No additional instructions."}</p>
            {Boolean(task.source_task_ids?.length) && (
              <>
                <h3>Reference tasks</h3>
                <p>
                  {task.source_task_ids
                    ?.map((source) => `#${source}`)
                    .join(", ")}
                </p>
              </>
            )}
          </div>
        </Card>
        <Card className={styles.card}>
          <div className={styles.sectionHeader}>
            <h2>Goals</h2>
            <span className={styles.muted}>
              {met}/{goals.rows.length} goals met on this page
            </span>
          </div>
          <TaskError message={goals.error} />
          {goals.rows.map((node) => (
            <div className={styles.item} key={node.id}>
              <div>
                <strong>{taskNodeTitle(node)}</strong>
              </div>
              <TaskStatus value={node.state} />
            </div>
          ))}
          {!goals.rows.length && (
            <TaskEmpty
              title={
                goals.loading
                  ? "Loading goals…"
                  : goals.error
                    ? "Goals unavailable"
                    : "No goals recorded"
              }
            >
              Goals appear here after the agent creates its plan.
            </TaskEmpty>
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
        </Card>
      </div>
      <Card className={styles.card}>
        <div className={styles.sectionHeader}>
          <h2>Execution</h2>
        </div>
        <div className={styles.sectionBody}>
          <dl className={styles.facts}>
            {[
              ["Status", <TaskStatus key="status" value={taskState(task)} />],
              ["Engine checkpoint", task.phase ?? "Not initialized"],
              ["Run state", task.run_state ?? "—"],
              ["Workers", task.workers ?? "—"],
              ["Run mode", task.mode ?? "—"],
              ["Queue position", task.queue_position ?? "—"],
              ["Created", dateTime(task.created_at)],
              ["Started", dateTime(task.started_at)],
              ["Ended", dateTime(task.ended_at)],
              ["Deadline", dateTime(task.deadline_at)],
            ].map(([label, value]) => (
              <div key={String(label)}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          {task.error && <div className={styles.inlineError}>{task.error}</div>}
          {task.control_reason && (
            <p className={styles.help}>Control reason: {task.control_reason}</p>
          )}
        </div>
      </Card>
    </div>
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
  const nodes = {
    ...page,
    rows: page.data?.nodes ?? [],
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
  const report = useTaskResource<string>(`/${id}/report?format=md`, 0);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<{ id: string; state: string } | null>(null);
  const key = useRef<string | null>(null);
  const lock = useRef(false);
  const status = useTaskResource<{ id: string; state: string; error?: string }>(
    job ? `/${id}/jobs/${job.id}` : null,
  );
  useEffect(() => {
    if (status.data?.state === "completed") report.reload();
  }, [status.data?.state, report.reload]);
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
    <Card className={styles.card}>
      <div className={styles.toolbar}>
        <strong>Task report</strong>
        <div>
          <a
            className={styles.download}
            href={`/api/tasks/${id}/report?format=md&download=true`}
          >
            Download Markdown
          </a>
          <a
            className={styles.download}
            href={`/api/tasks/${id}/report?format=json&download=true`}
          >
            JSON
          </a>
          <TaskButton onClick={report.reload} disabled={report.loading}>
            Refresh
          </TaskButton>
          <TaskButton
            variant="primary"
            disabled={pending || Boolean(active)}
            onClick={() => void generate()}
          >
            {pending
              ? "Requesting…"
              : active
                ? status.data?.state === "running"
                  ? "Generating…"
                  : "Report queued"
                : "Generate report"}
          </TaskButton>
        </div>
      </div>
      <div className={styles.sectionBody}>
        <TaskError message={report.error} />
        <TaskError message={error} />
        <TaskError message={status.error} />
        {job && (
          <p className={styles.help}>
            Report job #{job.id}: {status.data?.state ?? job.state}
            {status.data?.error ? ` · ${status.data.error}` : ""}
          </p>
        )}
        {report.data ? (
          <TaskMarkdown value={report.data} />
        ) : (
          <TaskEmpty
            title={report.loading ? "Loading report…" : "No report available"}
          >
            Generate a report from the recorded task findings.
          </TaskEmpty>
        )}
      </div>
    </Card>
  );
}
