"use client";
import { useMemo, useRef, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowClockwise";
import { taskRequest, useTaskResource } from "@/lib/task-client";
import {
  dateTime,
  taskNodeTitle,
  taskNodeSeverity,
  type Node,
  type PageInfo,
} from "@/lib/task-types";
import type { GraphNode } from "@/lib/task-graph";
import { DashboardSearch, DashboardSelect } from "../ui/dashboard-controls";
import { Card } from "../ui/card";
import {
  TaskButton,
  TaskDialog,
  TaskEmpty,
  TaskError,
  TaskPager,
  TaskStatus,
  TaskTable,
} from "./task-ui";
import { GraphInspector, nodeColors, useTaskGraph } from "./task-graphs";
import { RecordedJSON } from "./task-panels";
import base from "./tasks.module.css";
import styles from "./workspace.module.css";

export function BroadcastBoard({ id }: { id: string }) {
  const [kind, setKind] = useState("all"),
    [query, setQuery] = useState(""),
    [cursors, setCursors] = useState(["0"]),
    [selected, setSelected] = useState<GraphNode | null>(null);
  const params = new URLSearchParams({
    limit: "100",
    q: query,
  });
  if (cursors.at(-1) === "0") params.set("latest", "true");
  else params.set("before_id", cursors.at(-1)!);
  if (kind !== "all") params.set("kind", kind);
  const resource = useTaskResource<
    PageInfo & { nodes: GraphNode[]; next_before_id?: string | null }
  >(`/${id}/nodes?${params}`);
  return (
    <Card className={base.card}>
      <div className={base.toolbar}>
        <div>
          <DashboardSearch
            aria-label="Search broadcast records"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setCursors(["0"]);
            }}
            placeholder="Search content or node ID"
            maxLength={200}
          />
          <DashboardSelect
            label="Node type"
            value={kind}
            onValueChange={(v) => {
              setKind(v);
              setCursors(["0"]);
            }}
            options={[
              "all",
              "goal",
              "intent",
              "fact",
              "finding",
              "hint",
              "digest",
            ].map((v) => ({
              value: v,
              label:
                v === "all"
                  ? "All record types"
                  : v[0].toUpperCase() + v.slice(1),
            }))}
          />
        </div>
        <span className={base.muted}>Newest first · Updates every 5s</span>
      </div>
      <TaskError message={resource.error} />
      <div className={styles.broadcast}>
        {resource.data?.nodes.map((node) => (
          <article key={node.id} className={styles.broadcastItem}>
            <time>{dateTime(node.created_at)}</time>
            <span
              className={styles.timelineDot}
              style={{ background: nodeColors[node.kind] ?? "#626d7b" }}
            />
            <div>
              <div className={styles.inline}>
                <b style={{ color: nodeColors[node.kind] }}>{node.kind}</b>
                <span className={styles.subtle}>#{node.id}</span>
                <TaskStatus value={node.state} />
                <span className={styles.owner}>{node.owner ?? "Engine"}</span>
              </div>
              <button
                className={styles.broadcastText}
                onClick={() => setSelected(node)}
              >
                {taskNodeTitle(node)}
              </button>
              <small className={styles.subtle}>
                Updated {dateTime(node.updated_at)}
              </small>
            </div>
          </article>
        ))}
      </div>
      {!resource.data?.nodes.length && (
        <TaskEmpty
          title={resource.loading ? "Loading board…" : "No matching records"}
        >
          The shared board collects goals, intents, facts, findings and hints
          recorded by the engine.
        </TaskEmpty>
      )}
      <TaskPager
        more={resource.data?.has_more ?? false}
        canPrevious={cursors.length > 1}
        loading={resource.loading}
        onPrevious={() => setCursors((c) => c.slice(0, -1))}
        onNext={() => {
          if (resource.data?.next_before_id)
            setCursors((c) => [...c, resource.data!.next_before_id!]);
        }}
      />
      <GraphInspector
        id={id}
        node={selected}
        assets={false}
        onClose={() => setSelected(null)}
      />
    </Card>
  );
}

export function TestAssets({ id }: { id: string }) {
  const resource = useTaskGraph(id, true),
    [type, setType] = useState("all"),
    [query, setQuery] = useState(""),
    [selected, setSelected] = useState<GraphNode | null>(null);
  const direct = (resource.data?.nodes ?? []).filter((n) => !n.context_only);
  const rows = direct.filter(
    (n) =>
      (type === "all" || n.type === type) &&
      `${n.label} ${n.canonical_key}`
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  const columns = useMemo<ColumnDef<GraphNode>[]>(
    () => [
      {
        id: "asset",
        accessorFn: (n) => n.label,
        header: "Asset",
        cell: ({ row }) => (
          <button
            className={styles.assetLink}
            onClick={() => setSelected(row.original)}
          >
            {row.original.label}
            <small>
              #{row.original.id} · {row.original.canonical_key}
            </small>
          </button>
        ),
      },
      {
        accessorKey: "type",
        header: "Type",
        cell: (info) => String(info.getValue()).replaceAll("_", " "),
      },
      {
        id: "scope",
        header: "Scope",
        cell: ({ row }) => (
          <TaskStatus
            value={row.original.in_scope ? "In scope" : "Out of scope"}
          />
        ),
      },
      {
        id: "tested",
        header: "Coverage",
        cell: ({ row }) => (
          <TaskStatus
            value={
              row.original.tested
                ? "Tested"
                : row.original.coverage_eligible
                  ? "Untested"
                  : "Not targeted"
            }
          />
        ),
      },
      { accessorKey: "intent_count", header: "Intents" },
      { accessorKey: "fact_count", header: "Facts" },
      { accessorKey: "finding_count", header: "Findings" },
    ],
    [],
  );
  return (
    <Card className={base.card}>
      <div className={base.toolbar}>
        <div>
          <DashboardSearch
            aria-label="Search task assets"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search task assets"
          />
          <DashboardSelect
            label="Asset type"
            value={type}
            onValueChange={setType}
            options={[
              "all",
              "root_domain",
              "subdomain",
              "ip",
              "service",
              "endpoint",
            ].map((t) => ({
              value: t,
              label:
                t === "all"
                  ? `All assets (${direct.length})`
                  : `${t.replaceAll("_", " ")} (${direct.filter((n) => n.type === t).length})`,
            }))}
          />
        </div>
        <TaskButton onClick={resource.reload} disabled={resource.loading}>
          <ArrowClockwiseIcon size={14} />
          Refresh
        </TaskButton>
      </div>
      <TaskError message={resource.error} />
      <TaskTable label="Task assets" rows={rows} columns={columns} />
      {!rows.length && (
        <TaskEmpty
          title={
            resource.loading ? "Loading assets…" : "No matching task assets"
          }
        >
          Assets linked by the engine or task scope appear here.
        </TaskEmpty>
      )}
      {resource.data && !resource.data.complete && (
        <div className={base.toolbar}>
          <span>
            Partial asset list · {resource.data.nodes.length}/
            {resource.data.total_nodes} graph nodes loaded, including context
            ancestors.
          </span>
          <TaskButton onClick={resource.loadMore}>Load more assets</TaskButton>
        </div>
      )}
      <div className={styles.graphFooter}>
        Tested means an anchored fact or finding exists; it does not measure
        testing completeness.
      </div>
      <GraphInspector
        id={id}
        node={selected}
        assets
        onClose={() => setSelected(null)}
      />
    </Card>
  );
}

type Job = {
  id: string;
  kind: string;
  finding_id: string | null;
  state: string;
  created_at: string;
  error?: string;
  notes: string;
  result?: unknown;
};
export function TaskRetests({ id }: { id: string }) {
  const [cursors, setCursors] = useState(["0"]),
    [findingCursor, setFindingCursor] = useState(["0"]);
  const findings = useTaskResource<PageInfo & { nodes: Node[] }>(
    `/${id}/nodes?kind=finding&limit=100&after_id=${findingCursor.at(-1)}`,
  );
  const jobs = useTaskResource<PageInfo & { jobs: Job[] }>(
    `/${id}/jobs?limit=100&after_id=${cursors.at(-1)}`,
  );
  const [finding, setFinding] = useState<Node | null>(null),
    [notes, setNotes] = useState(""),
    [pending, setPending] = useState(false),
    [error, setError] = useState<string | null>(null),
    [selected, setSelected] = useState<Job | null>(null);
  const requestKey = useRef<string | null>(null),
    lock = useRef(false);
  async function submit() {
    if (!finding || lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    requestKey.current ??= crypto.randomUUID();
    try {
      await taskRequest(`/${id}/findings/${finding.id}/retests`, {
        method: "POST",
        body: JSON.stringify({ notes, request_key: requestKey.current }),
      });
      setFinding(null);
      setNotes("");
      requestKey.current = null;
      jobs.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not request retest.");
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  return (
    <div className={base.stack}>
      <Card className={base.card}>
        <div className={base.sectionHeader}>
          <h2>Retest findings</h2>
          <span className={base.muted}>
            Requests run through the Retester agent
          </span>
        </div>
        <TaskError message={findings.error} />
        {findings.data?.nodes.map((node) => (
          <div key={node.id} className={base.item}>
            <div>
              <strong>{taskNodeTitle(node)}</strong>
              <span className={base.meta}>
                #{node.id} · {taskNodeSeverity(node)} · {node.state}
              </span>
            </div>
            <TaskButton
              onClick={() => {
                setFinding(node);
                setError(null);
                setNotes("");
                requestKey.current = null;
              }}
            >
              Request retest
            </TaskButton>
          </div>
        ))}
        {!findings.data?.nodes.length && (
          <TaskEmpty
            title={
              findings.loading ? "Loading findings…" : "No findings to retest"
            }
          >
            Saved findings can be queued for a separate verification run.
          </TaskEmpty>
        )}
        <TaskPager
          more={findings.data?.has_more ?? false}
          canPrevious={findingCursor.length > 1}
          loading={findings.loading}
          onPrevious={() => setFindingCursor((c) => c.slice(0, -1))}
          onNext={() => {
            if (findings.data?.next_after_id)
              setFindingCursor((c) => [...c, findings.data!.next_after_id!]);
          }}
        />
      </Card>
      <Card className={base.card}>
        <div className={base.sectionHeader}>
          <h2>Operation history</h2>
          <TaskButton onClick={jobs.reload} disabled={jobs.loading}>
            Refresh
          </TaskButton>
        </div>
        <TaskError message={jobs.error} />
        {jobs.data?.jobs.map((job) => (
          <div className={base.item} key={job.id}>
            <div>
              <strong>
                {job.kind.replaceAll("_", " ")} #{job.id}
              </strong>
              <span className={base.meta}>
                {job.finding_id ? `Finding #${job.finding_id} · ` : ""}
                {dateTime(job.created_at)}
              </span>
              {job.error && <p className={base.inlineError}>{job.error}</p>}
            </div>
            <TaskStatus value={job.state} />
            <TaskButton onClick={() => setSelected(job)}>
              View result
            </TaskButton>
          </div>
        ))}
        {!jobs.data?.jobs.length && (
          <TaskEmpty
            title={jobs.loading ? "Loading operations…" : "No operations yet"}
          />
        )}
        <TaskPager
          more={jobs.data?.has_more ?? false}
          canPrevious={cursors.length > 1}
          loading={jobs.loading}
          onPrevious={() => setCursors((c) => c.slice(0, -1))}
          onNext={() => {
            if (jobs.data?.next_after_id)
              setCursors((c) => [...c, jobs.data!.next_after_id!]);
          }}
        />
      </Card>
      <TaskDialog
        open={!!finding}
        onOpenChange={(open) => {
          if (!open) setFinding(null);
        }}
        title="Request a retest"
        description="The Retester can issue new target requests within this task's scope. This queues a real agent operation."
        pending={pending}
      >
        <strong>{finding && taskNodeTitle(finding)}</strong>
        <div className={base.field}>
          <label htmlFor="retest-notes">Verification instructions</label>
          <textarea
            id="retest-notes"
            className={base.textarea}
            rows={4}
            value={notes}
            maxLength={4000}
            onChange={(e) => {
              setNotes(e.target.value);
              requestKey.current = null;
            }}
            disabled={pending}
          />
        </div>
        <TaskError message={error} />
        <div className={base.dialogFooter}>
          <TaskButton onClick={() => setFinding(null)} disabled={pending}>
            Cancel
          </TaskButton>
          <TaskButton
            variant="primary"
            onClick={() => void submit()}
            disabled={pending}
          >
            {pending ? "Queueing…" : "Queue retest"}
          </TaskButton>
        </div>
      </TaskDialog>
      <TaskDialog
        open={!!selected}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
        title={`Operation #${selected?.id ?? ""}`}
        description="Saved operation result"
        sheet
      >
        {selected && <JobDetail id={id} job={selected} />}
      </TaskDialog>
    </div>
  );
}
function JobDetail({ id, job }: { id: string; job: Job }) {
  const resource = useTaskResource<Job>(`/${id}/jobs/${job.id}`);
  const retests = useTaskResource<Record<string, unknown>>(
    job.finding_id && job.kind === "retest"
      ? `/${id}/findings/${job.finding_id}/retests?limit=100`
      : null,
  );
  return (
    <>
      <TaskError message={resource.error} />
      <RecordedJSON value={resource.data ?? job} />
      {retests.data && (
        <>
          <h3>Saved retest results</h3>
          <RecordedJSON value={retests.data} />
        </>
      )}
    </>
  );
}
