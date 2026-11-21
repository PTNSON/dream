"use client";
import { useCallback, useRef, useState } from "react";
import * as Tabs from "@radix-ui/react-tabs";
import { Plus, Trash2 } from "lucide-react";
import { systemRequest } from "@/lib/system-client";
import { Button } from "../ui/button";
import { TabsList } from "../ui/tabs";
import { AssetSearch, AssetTable, AssetTypeTabs, useAssetInventory, type Asset, type AssetType, type ReadAssets } from "../features/asset-inventory";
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
import { GraphInspector, nodeColors } from "./task-graphs";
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
  const [type, setType] = useState<AssetType>("root_domain");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Asset | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const read = useCallback<ReadAssets>((query, signal) => taskRequest("/" + id + "/assets?" + query, { signal }), [id]);
  const inventory = useAssetInventory(read, type, query);

  async function change(asset: Asset, action: "add" | "remove") {
    setBusy(true);
    setError(null);
    try {
      await taskRequest("/" + id + "/assets" + (action === "remove" ? "/" + asset.id : ""), {
        method: action === "add" ? "POST" : "DELETE",
        ...(action === "add" ? { body: JSON.stringify({ asset_id: asset.id }) } : {}),
      });
      setAdding(false);
      setRemoving(null);
      if (action === "add") {
        setType(asset.type);
        setQuery("");
      }
      inventory.reset();
      inventory.reload();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const total = inventory.counts && Object.values(inventory.counts).reduce((sum, count) => sum + count, 0);

  return (
    <section className="flex min-w-0 flex-col gap-3">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold">Test assets</h2>
          <p className="text-xs text-muted-foreground">{total !== null ? "Total linked to this task: " + total + " assets" : "Assets linked to this task"}</p>
        </div>
        <Button size="sm" onClick={() => { setError(null); setAdding(true); }}><Plus /> Add test assets</Button>
      </header>
      <TaskError message={inventory.error} />
      <Tabs.Root value={type} className="flex min-w-0 flex-col gap-2"
        onValueChange={(value) => { setType(value as AssetType); setQuery(""); inventory.reset(); }}>
        <TabsList aria-label="Test asset categories"><AssetTypeTabs counts={inventory.counts} /></TabsList>
        <Tabs.Content value={type} className="flex min-w-0 flex-col gap-2 outline-none">
          <AssetSearch label="Search task assets" value={query} onChange={(value) => { setQuery(value); inventory.reset(); }} />
          <AssetTable label="Test assets" type={type} inventory={inventory}
            onInspect={(asset) => setSelected({ ...asset, kind: "asset", state: "" })}
            action={(asset) => asset.manually_linked && (
              <Button size="icon-sm" variant="ghost" className="text-muted-foreground hover:text-red-600"
                aria-label={"Detach " + asset.label} onClick={() => { setError(null); setRemoving(asset); }}>
                <Trash2 />
              </Button>
            )} />
        </Tabs.Content>
      </Tabs.Root>
      {adding && <TaskAssetPicker onClose={() => setAdding(false)} onAdd={(asset) => void change(asset, "add")} busy={busy} error={error} />}
      <TaskDialog open={!!removing} onOpenChange={(open) => { if (!open) setRemoving(null); }}
        title="Detach test asset" description={removing?.label ?? ""} pending={busy}>
        <TaskError message={error} />
        <div className="mt-4 flex justify-end gap-2">
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setRemoving(null)}>Cancel</Button>
          <Button size="sm" variant="destructive" disabled={busy} onClick={() => removing && void change(removing, "remove")}>Detach</Button>
        </div>
      </TaskDialog>
      <GraphInspector id={id} node={selected} assets onClose={() => setSelected(null)} />
    </section>
  );
}

const readGlobalAssets: ReadAssets = (query, signal) => systemRequest("assets/list?" + query, { signal });

function TaskAssetPicker({ onClose, onAdd, busy, error }: {
  onClose: () => void;
  onAdd: (asset: Asset) => void; busy: boolean; error: string | null;
}) {
  const [query, setQuery] = useState("");
  const inventory = useAssetInventory(readGlobalAssets, null, query);
  return (
    <TaskDialog open onOpenChange={(open) => { if (!open) onClose(); }} title="Add test assets"
      description="Choose an existing asset from the inventory." sheet pending={busy}>
      <div className="flex flex-col gap-3">
        <AssetSearch label="Search inventory" value={query} onChange={(value) => { setQuery(value); inventory.reset(); }} />
        <TaskError message={error ?? inventory.error} />
        <AssetTable label="Available assets" type={null} inventory={inventory} showCompany
          action={(asset) => <Button size="sm" variant="outline" disabled={busy} aria-label={"Link " + asset.label} onClick={() => onAdd(asset)}>Link</Button>} />
      </div>
    </TaskDialog>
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
