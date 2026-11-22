"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { ArrowLeft, Box, GitBranch, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { taskRequest, useTaskResource } from "@/lib/task-client";
import { dateTime } from "@/lib/task-types";
import { SeverityBadge } from "../severity-badge";
import { RecordedJSON, TaskMarkdown } from "../tasks/task-panels";
import { Button, Check, ErrorMessage, Sheet, Tag } from "../system/system-ui";
import { GovernanceEmpty, GovernanceTabs } from "../system/governance-ui";
import { severities, useFindingRead, type FindingAsset, type FindingState } from "./findings-data";
import { FindingStateBadge } from "./findings-table";
import shared from "../system/governance.module.css";
import system from "../system/system.module.css";
import css from "./findings.module.css";

type Finding = {
  id: string; task_id: string; task_goal: string; state: FindingState;
  created_at: string; updated_at: string; owner: string | null;
  assets: FindingAsset[]; parents: string[]; yields: string[]; from_intent: string | null;
  report_status: "missing" | "unversioned" | "current" | "stale";
  payload: { title?: string; detail?: string; description?: string; severity?: string; report?: string;
    category?: string; vulnclass?: string; remediation?: string; poc?: string };
};
type Binding = {
  id: string; role: string; note: string; source_id: string; source_kind: "traffic" | "activity";
  summary?: { method?: string; url?: string; status?: number; command?: string };
  content?: unknown;
};
type EvidencePage = { bindings: Binding[]; next_after_position: number | null };
type TrafficRow = { id: string; method: string; url: string; status: number | null };
type RetestPage = { retests: { id: string; conclusion: string; detail: string | null; created_at: string; finalized: boolean }[];
  next_after_id: string | null };
const reportLabels = { missing: "No report", unversioned: "Unversioned", current: "Current", stale: "Out of date" };

export function FindingDetail({ id }: { id: string }) {
  const resource = useFindingRead<Finding>("findings/" + id);
  const finding = resource.data;
  const back = <Link href="/findings" className={shared.inline + " " + css.link}><ArrowLeft size={16} /> Findings</Link>;
  if (!finding) return <div className={shared.page}>
    {back}
    <ErrorMessage message={resource.error} />
    <div className={shared.panel}><GovernanceEmpty icon={<ShieldAlert />}
      title={resource.loading ? "Loading finding…" : "Finding unavailable"} /></div>
  </div>;

  const title = finding.payload.title?.trim() || "Untitled finding";
  const rawSeverity = finding.payload.severity?.trim().toLowerCase() ?? "unrated";
  const severity = severities.some((value) => value === rawSeverity) ? rawSeverity : "unrated";
  const category = finding.payload.vulnclass || finding.payload.category;
  return <div className={shared.page}>
    <nav aria-label="Finding breadcrumb" className={css.crumbs}>{back}<span aria-hidden="true">/</span><code>#{finding.id}</code></nav>
    <header className={css.top}>
      <h1 className={css.detailTitle + " text-xl font-semibold"}>{title}</h1>
      <div className={shared.inline}><SeverityBadge severity={severity} /><FindingStateBadge state={finding.state} /></div>
    </header>
    <GovernanceTabs label="Finding detail" tabs={[
      { key: "overview", label: "Overview", content:
        <div className={css.detailLayout}>
          <div className={css.detailStack}>
            <DetailCard title="Summary">
              {finding.payload.detail || finding.payload.description ?
                <TaskMarkdown value={finding.payload.detail || finding.payload.description || ""} /> :
                <p className={css.muted}>No summary recorded.</p>}
            </DetailCard>
            {finding.payload.poc && <DetailCard title="Proof of concept">
              <pre className="whitespace-pre-wrap break-words overflow-x-auto rounded bg-muted p-3 font-mono text-xs">{finding.payload.poc}</pre>
            </DetailCard>}
            <FindingEvidence taskId={finding.task_id} findingId={finding.id} />
            <DetailCard title="Report" action={<Tag tone={finding.report_status === "stale" ? "amber" : "neutral"}>
              {reportLabels[finding.report_status]}
            </Tag>}>
              {finding.payload.report ? <TaskMarkdown value={finding.payload.report} /> :
                <p className={css.muted}>No saved report for this finding.</p>}
            </DetailCard>
            {finding.payload.remediation && <DetailCard title="Remediation">
              <TaskMarkdown value={finding.payload.remediation} />
            </DetailCard>}
            <ValidationHistory taskId={finding.task_id} findingId={finding.id} />
          </div>
          <DetailCard title="Status">
            <dl className={css.detailMeta}>
              <div><dt>Finding ID</dt><dd><code>#{finding.id}</code></dd></div>
              <div><dt>Severity</dt><dd><SeverityBadge severity={severity} /></dd></div>
              <div><dt>Status</dt><dd><FindingStateBadge state={finding.state} /></dd></div>
              <div><dt>Category</dt><dd>{category || "Unclassified"}</dd></div>
              <div><dt>Source task</dt><dd><Link className={css.link} href={"/tasks/" + finding.task_id}>
                {finding.task_goal || "Task #" + finding.task_id}</Link></dd></div>
              <div><dt>Recorded by</dt><dd>{finding.owner || "—"}</dd></div>
              <div><dt>First recorded</dt><dd>{dateTime(finding.created_at)}</dd></div>
              <div><dt>Last updated</dt><dd>{dateTime(finding.updated_at)}</dd></div>
              <div><dt>Affected assets</dt><dd><AssetLabels assets={finding.assets} /></dd></div>
            </dl>
          </DetailCard>
        </div>,
      },
      { key: "lineage", label: "Lineage", content: <DetailCard title="Finding lineage">
        <div className={css.lineage}>
          <Link className={shared.inline + " " + css.link} href={"/tasks/" + finding.task_id}>
            <GitBranch size={15} /> Task #{finding.task_id} · {finding.task_goal}
          </Link>
          {finding.from_intent && <p>Recorded from intent <code>#{finding.from_intent}</code></p>}
          {finding.parents.length > 0 && <p>Parent nodes {finding.parents.map((parent) => "#" + parent).join(", ")}</p>}
          <p>Finding <code>#{finding.id}</code> · {title}</p>
          {finding.yields.length > 0 && <p>Linked result nodes {finding.yields.map((child) => "#" + child).join(", ")}</p>}
          <strong>Affected assets</strong><AssetLabels assets={finding.assets} />
        </div>
      </DetailCard> },
    ]} />
  </div>;
}

function AssetLabels({ assets }: { assets: FindingAsset[] }) {
  return assets.length ? <ul className={css.assetList}>
    {assets.map((asset) => <li key={asset.id} className={shared.inline}>
      <Box size={14} className="shrink-0" /><span>{asset.label}</span>
    </li>)}
  </ul> : <span className={css.muted}>No linked asset</span>;
}

function DetailCard({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return <section className={shared.panel} aria-label={title}>
    <header className={css.panelHeader}><h2>{title}</h2>{action}</header>
    <div className={css.detailBody}>{children}</div>
  </section>;
}

function FindingEvidence({ taskId, findingId }: { taskId: string; findingId: string }) {
  const path = "/" + taskId + "/findings/" + findingId + "/evidence";
  const [pages, setPages] = useState([-1]);
  const [selected, setSelected] = useState<Binding | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const evidence = useTaskResource<EvidencePage>(path + "?limit=20&after_position=" + pages.at(-1), 0);
  const snapshot = useTaskResource<EvidencePage>(selected ? path + "/" + selected.id : null, 0);
  const [picker, setPicker] = useState(false);
  const [pickerRows, setPickerRows] = useState<TrafficRow[] | null>(null);
  const [pickerSelected, setPickerSelected] = useState<Set<string>>(() => new Set());
  const [pickerError, setPickerError] = useState<string | null>(null);
  const [pickerBusy, setPickerBusy] = useState(false);
  const next = evidence.data?.next_after_position;
  const rows = evidence.data?.bindings ?? [];

  function openPicker() {
    setPicker(true);
    setPickerRows(null);
    setPickerError(null);
    setPickerSelected(new Set());
    void taskRequest<{ traffic: TrafficRow[] }>(
      `/${taskId}/traffic?limit=100&sort=time&order=desc`,
    )
      .then((result) => setPickerRows(result.traffic ?? []))
      .catch((cause) =>
        setPickerError(
          cause instanceof Error ? cause.message : "Could not load traffic.",
        ),
      );
  }

  async function addEvidence() {
    if (pickerSelected.size === 0) return;
    setPickerBusy(true);
    setPickerError(null);
    try {
      await taskRequest(`/${taskId}/findings/${findingId}/evidence`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          traffic_refs: [...pickerSelected].map((id) => ({
            traffic_id: Number(id),
          })),
        }),
      });
      toast.success(
        `Attached ${pickerSelected.size} exchange${pickerSelected.size === 1 ? "" : "s"} to this finding`,
      );
      setPicker(false);
      evidence.reload();
    } catch (cause) {
      setPickerError(
        cause instanceof Error ? cause.message : "Could not attach evidence.",
      );
    } finally {
      setPickerBusy(false);
    }
  }

  async function removeBinding(binding: Binding) {
    setRemoving(binding.id);
    try {
      await taskRequest(`/${taskId}/findings/${findingId}/evidence/${binding.id}`, {
        method: "DELETE",
      });
      toast.success("Evidence unlinked from this finding");
      if (selected?.id === binding.id) setSelected(null);
      evidence.reload();
    } catch (cause) {
      toast.error(
        cause instanceof Error ? cause.message : "Could not remove evidence.",
      );
    } finally {
      setRemoving(null);
    }
  }

  return <DetailCard title="Bound evidence" action={
    <Button onClick={openPicker}>Add evidence</Button>
  }>
    <ErrorMessage message={evidence.error} />
    {rows.map((item) => {
      const summary = item.summary;
      const label = item.source_kind === "traffic" ? "HTTP capture" : "Activity record";
      return <div className={css.binding} key={item.id}>
        <div><strong>{label} #{item.source_id} <Tag>{item.role}</Tag></strong>
          <p>{item.note || (summary?.url ? [summary.method, summary.status, summary.url].filter(Boolean).join(" ") : "Saved activity evidence")}</p>
        </div>
        <div className={shared.inline}>
          <Button onClick={() => setSelected(item)}>Inspect</Button>
          <Button variant="danger" disabled={removing === item.id}
            onClick={() => void removeBinding(item)}>
            {removing === item.id ? "Removing…" : "Remove"}
          </Button>
        </div>
      </div>;
    })}
    {!rows.length && !evidence.error && <p className={css.muted}>{evidence.loading ? "Loading evidence…" : "No evidence bound to this finding."}</p>}
    {(pages.length > 1 || next != null) && <div className={shared.actions + " mt-3"}>
      <Button disabled={evidence.loading || pages.length === 1} onClick={() => setPages((value) => value.slice(0, -1))}>Previous</Button>
      <Button disabled={evidence.loading || next == null} onClick={() => { if (next != null) setPages([...pages, next]); }}>Next</Button>
    </div>}
    <Sheet open={selected !== null} onClose={() => setSelected(null)} title="Evidence snapshot"
      description={selected ? "Saved " + selected.source_kind + " record #" + selected.source_id : "Saved evidence"} wide>
      <div className={system.editorBody}>
        <ErrorMessage message={snapshot.error} />
        {snapshot.loading ? <p role="status">Loading snapshot…</p> :
          snapshot.data?.bindings[0] && <RecordedJSON value={snapshot.data.bindings[0].content} />}
      </div>
    </Sheet>
    <Sheet open={picker} onClose={() => setPicker(false)} title="Add evidence"
      description="Attach saved HTTP exchanges from this task to the finding. The originals stay stored; snapshots are preserved even if traffic is later removed.">
      <div className={css.pickerBody}>
        <ErrorMessage message={pickerError} />
        {!pickerRows ? <p className={css.muted}>{pickerError ? "Could not load traffic." : "Loading task traffic…"}</p> :
          pickerRows.length === 0 ? <p className={css.muted}>No saved traffic in this task.</p> :
          <div className={css.pickerList}>
            {pickerRows.map((row) => (
              <div key={row.id} className={css.pickerRow}>
                <Check checked={pickerSelected.has(row.id)}
                  onCheckedChange={(value) => setPickerSelected((previous) => {
                    const nextSet = new Set(previous);
                    if (value) nextSet.add(row.id); else nextSet.delete(row.id);
                    return nextSet;
                  })}
                  label={<span className={css.pickerLabel}>
                    <Tag tone="violet">{row.method}</Tag>
                    <Tag tone={row.status != null && row.status >= 400 ? "red" : "green"}>{row.status ?? "—"}</Tag>
                    <span className={css.pickerUrl}>{row.url}</span>
                  </span>} />
              </div>
            ))}
          </div>}
        <div className={shared.actions}>
          <Button disabled={pickerSelected.size === 0 || pickerBusy} onClick={() => void addEvidence()}>
            {pickerBusy ? "Attaching…" : `Attach (${pickerSelected.size})`}
          </Button>
        </div>
      </div>
    </Sheet>
  </DetailCard>;
}

function ValidationHistory({ taskId, findingId }: { taskId: string; findingId: string }) {
  const [cursors, setCursors] = useState(["0"]);
  const path = "/" + taskId + "/findings/" + findingId + "/retests?limit=20&after_id=" + cursors.at(-1);
  const history = useTaskResource<RetestPage>(path, 0);
  const next = history.data?.next_after_id;
  const rows = history.data?.retests ?? [];
  return <DetailCard title="Validation history">
    <ErrorMessage message={history.error} />
    {rows.map((record) => <div key={record.id} className={css.binding}>
      <div><strong>{record.conclusion.replaceAll("_", " ")}</strong>
        {record.detail && <p>{record.detail}</p>}</div>
      <span className={css.date}>{record.finalized ? dateTime(record.created_at) : "Pending"}</span>
    </div>)}
    {!rows.length && !history.error &&
      <p className={css.muted}>{history.loading ? "Loading history…" : "No validation records saved."}</p>}
    {(cursors.length > 1 || next) && <div className={shared.actions + " mt-3"}>
      <Button disabled={history.loading || cursors.length === 1} onClick={() => setCursors((value) => value.slice(0, -1))}>Previous</Button>
      <Button disabled={history.loading || !next} onClick={() => { if (next) setCursors([...cursors, next]); }}>Next</Button>
    </div>}
  </DetailCard>;
}
