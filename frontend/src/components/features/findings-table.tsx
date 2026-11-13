"use client";

import { Fragment, useId, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, Bug, ChevronDown, ChevronRight } from "lucide-react";
import { dateTime } from "@/lib/task-types";
import { SeverityBadge } from "../severity-badge";
import { Button, Check, ErrorMessage, Select, Tag } from "../system/system-ui";
import { GovernanceEmpty, GovernanceTable } from "../system/governance-ui";
import { findingsPath, useFindingRead, type FindingGroup, type FindingPage, type FindingRow, type FindingState } from "./findings-data";
import shared from "../system/governance.module.css";
import css from "./findings.module.css";

export type FindingSelection = {
  selected: ReadonlyMap<string, FindingRow>;
  onSelect: (rows: FindingRow[], checked: boolean) => void;
};

export function FindingStateBadge({ state }: { state: FindingState }) {
  return <Tag tone={state === "confirmed" ? "green" : "neutral"}>
    {state === "confirmed" ? "Confirmed" : "Dismissed"}
  </Tag>;
}

export function FindingsResults({ query, revision, selection, heading = "Findings", nested = false }: {
  query: string; revision: number; selection: FindingSelection; heading?: string; nested?: boolean;
}) {
  const [page, setPage] = useState(1);
  const [limit, setLimit] = useState(20);
  const resource = useFindingRead<FindingPage<FindingRow>>(findingsPath("findings", query, { page, limit }), revision);
  const rows = resource.data?.items ?? [];
  return <section className={nested ? css.groupBody : shared.panel} aria-label={heading}>
    {!nested && <div className={css.panelHeader}>
      <h2>{heading}</h2>{resource.data && <span className={css.muted}>
        {resource.data.total.toLocaleString()} {resource.data.total === 1 ? "result" : "results"}
      </span>}
    </div>}
    <ErrorMessage message={resource.error} />
    {rows.length ? <FindingsTable rows={rows} selection={selection} label={heading} /> :
      <GovernanceEmpty icon={<Bug />}
        title={resource.loading ? "Loading findings…" : resource.error ? "Findings unavailable" : "No matching findings"} />}
    {resource.data && resource.data.total > 0 && <FindingsPagination
      current={resource.data.page} limit={limit} total={resource.data.total} loading={resource.loading}
      onPage={setPage} onLimit={(size) => { setLimit(size); setPage(1); }} />}
  </section>;
}

function FindingsTable({ rows, selection, label }: {
  rows: FindingRow[]; selection: FindingSelection; label: string;
}) {
  const [expanded, setExpanded] = useState<string | null>(null);
  const prefix = useId();
  const headers = [
    {
      label: "Select findings",
      content: <Check checked={rows.every(({ id }) => selection.selected.has(id))}
        label={<span className="sr-only">Select this page</span>}
        onCheckedChange={(checked) => selection.onSelect(rows, checked)} />,
    },
    "Details", "Severity", "Finding", "Task", "Status", "Category", "Found", "Asset",
  ];
  return <GovernanceTable label={label} headers={headers}>
    {rows.map((row) => {
      const open = expanded === row.id;
      const panel = prefix + row.id;
      return <Fragment key={row.id}>
        <tr data-expanded={open}>
          <td className={css.checkCell}><Check checked={selection.selected.has(row.id)}
            label={<span className="sr-only">Select {row.title}</span>}
            onCheckedChange={(checked) => selection.onSelect([row], checked)} /></td>
          <td className={css.expander}><button type="button" className={shared.iconButton}
            onClick={() => setExpanded(open ? null : row.id)} aria-expanded={open}
            aria-controls={open ? panel : undefined} aria-label={(open ? "Collapse " : "Expand ") + row.title}>
            {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
          </button></td>
          <td><SeverityBadge severity={row.severity} /></td>
          <td className={css.titleCell}><div className={css.rowHeader}>
            <Link href={"/findings/" + row.id}>{row.title}</Link>
            <small>#{row.id}</small>
          </div></td>
          <td><Link className={css.link + " " + css.truncate} title={row.task_goal}
            href={"/tasks/" + row.task_id}>{row.task_goal || "Task #" + row.task_id}</Link></td>
          <td><FindingStateBadge state={row.state} /></td>
          <td>{row.category || "—"}</td>
          <td className={css.date}><time dateTime={row.created_at}>{dateTime(row.created_at)}</time></td>
          <td className={css.assetColumn}>
            {row.assets[0] ? <span className={css.truncate} title={row.assets[0].label}>{row.assets[0].label}</span> : "—"}
          </td>
        </tr>
        {open && <tr><td data-detail="true" colSpan={headers.length}>
          <section id={panel} className={shared.detail} aria-label={"Summary for " + row.title}>
            <p className={css.inlineSummary}>{row.summary || "No summary recorded."}</p>
            {row.assets.length > 0 && <div className={shared.inline + " flex-wrap"}>
              {row.assets.map((asset) => <Tag key={asset.id}>{asset.label}</Tag>)}
            </div>}
            <Link className={css.link + " " + shared.inline} href={"/findings/" + row.id}>Open details <ArrowUpRight size={14} /></Link>
          </section>
        </td></tr>}
      </Fragment>;
    })}
  </GovernanceTable>;
}

export function FindingsGroups({ query, revision, selection }: {
  query: string; revision: number; selection: FindingSelection;
}) {
  const [page, setPage] = useState(1);
  const [limit, setLimit] = useState(10);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const resource = useFindingRead<FindingPage<FindingGroup>>(findingsPath("findings/groups", query, { page, limit }), revision);
  return <div className={css.groups}>
    <ErrorMessage message={resource.error} />
    {!resource.data?.items.length && <div className={shared.panel}>
      <GovernanceEmpty icon={<Bug />}
        title={resource.loading ? "Loading task groups…" : resource.error ? "Task groups unavailable" : "No tasks with matching findings"} />
    </div>}
    {resource.data?.items.map((group) => {
      const open = expanded.has(group.id);
      const groupQuery = new URLSearchParams(query);
      groupQuery.set("task_id", group.id);
      return <section key={group.id} className={shared.panel}>
        <button type="button" className={css.groupHeader} aria-expanded={open}
          aria-controls={open ? "findings-task-" + group.id : undefined}
          onClick={() => setExpanded((previous) => {
            const next = new Set(previous);
            if (open) next.delete(group.id); else next.add(group.id);
            return next;
          })}>
          {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
          <span className={css.groupTitle}><strong>{group.goal}</strong><small>Task #{group.id}</small></span>
          {group.critical > 0 && <Tag tone="red">{group.critical} critical</Tag>}
          {group.high > 0 && <Tag tone="amber">{group.high} high</Tag>}
          <Tag>{group.count} findings</Tag>
        </button>
        {open && <div id={"findings-task-" + group.id}>
          <FindingsResults query={groupQuery.toString()}
            revision={revision} selection={selection} nested heading={"Findings for task " + group.id} />
        </div>}
      </section>;
    })}
    {resource.data && resource.data.total > 0 && <FindingsPagination
      current={resource.data.page} limit={limit} total={resource.data.total} loading={resource.loading} noun="tasks"
      onPage={setPage} onLimit={(size) => { setLimit(size); setPage(1); }} />}
  </div>;
}

function FindingsPagination({ current, limit, total, loading, onPage, onLimit, noun = "findings" }: {
  current: number; limit: number; total: number; loading: boolean;
  onPage: (page: number) => void; onLimit: (limit: number) => void; noun?: string;
}) {
  const pages = Math.max(1, Math.ceil(total / limit));
  return <footer className={shared.pager}>
    <span>{(current - 1) * limit + 1}–{Math.min(current * limit, total)} of {total.toLocaleString()} {noun}</span>
    <div className={shared.actions}>
      <Select label={noun + " per page"} value={String(limit)} onValueChange={(value) => onLimit(Number(value))}
        options={[10, 20, 50].map((size) => ({ value: String(size), label: size + " / page" }))} />
      <Button disabled={loading || current <= 1} onClick={() => onPage(current - 1)}>Previous</Button>
      <span>Page {current} of {pages}</span>
      <Button disabled={loading || current >= pages} onClick={() => onPage(current + 1)}>Next</Button>
    </div>
  </footer>;
}
