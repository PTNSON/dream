"use client";

import { Fragment, useCallback, useDeferredValue, useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { ChevronDown, ChevronRight, ClipboardList, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { parse, stringify } from "lossless-json";
import { systemRequest } from "@/lib/system-client";
import type { InterceptApproval, InterceptRuleInput } from "@/lib/system-types";
import { dateTime } from "@/lib/task-types";
import { Button, ErrorMessage, Field, Input, Refresh, Select, Tag } from "./system-ui";
import { CursorPager, GovernanceEmpty, GovernanceHeading, GovernanceTable, useCursorPage } from "./governance-ui";
import css from "./governance.module.css";
import styles from "./system.module.css";

const path = "intercept/approvals";
const labels = { pending: "Pending", allowed: "Allowed", denied: "Denied", timeout: "Timed out", cancelled: "Cancelled" };
const tones = { pending: "amber", allowed: "green", denied: "red", timeout: "amber", cancelled: "neutral" } as const;
const statuses = [
  { value: "all", label: "All decisions" },
  ...Object.entries(labels).filter(([value]) => value !== "pending").map(([value, label]) => ({ value, label })),
];
type Detail = InterceptApproval & {
  tool_input: string;
  tool_result: string | null;
  tool_result_status: string | null;
  rule_snapshot: Pick<InterceptRuleInput, "action" | "priority" | "match_target" | "match_type" | "pattern"> | null;
};
type Decide = (record: InterceptApproval, action: "allow" | "deny") => void;
type TableActions = { open: string | null; onOpen: (id: string | null) => void; busy: boolean; decide: Decide };

function prettyJSON(text: string) {
  try { return stringify(parse(text), null, 2) ?? text; }
  catch { return text; }
}

export function ApprovalsPage() {
  const [pending, setPending] = useState<InterceptApproval[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("all");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const pendingRequest = useRef<Promise<void> | null>(null);
  const previous = useRef<InterceptApproval[]>([]);
  const search = useDeferredValue(query.trim());

  const reload = useCallback((manual = false) => {
    if (pendingRequest.current) return pendingRequest.current;
    if (manual) setLoading(true);
    pendingRequest.current = systemRequest<InterceptApproval[]>(path + "/pending")
      .then((rows) => {
        if (previous.current.some((record) => !rows.some((next) => next.id === record.id))) {
          setRevision((value) => value + 1);
        }
        previous.current = rows;
        setPending(rows);
        setError(null);
      })
      .catch((error: Error) => setError(error.message))
      .finally(() => {
        pendingRequest.current = null;
        setLoading(false);
      });
    return pendingRequest.current;
  }, []);
  useEffect(() => {
    void reload();
    const timer = window.setInterval(() => {
      if (!document.hidden) void reload();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [reload]);

  async function decide(record: InterceptApproval, action: "allow" | "deny") {
    setBusy(true);
    try {
      await systemRequest(path + "/" + record.id + "/decide", {
        method: "POST", body: JSON.stringify({ action }),
      });
      toast.success(action === "allow" ? "Tool call approved" : "Tool call denied");
      setStatus("all");
      setQuery("");
    } catch (error) {
      toast.error((error as Error).message);
    } finally {
      await reload();
      setBusy(false);
    }
  }

  const actions = { open, onOpen: setOpen, busy, decide };
  return <div className={css.page}>
    <GovernanceHeading icon={<ClipboardList size={20} />} title="Approval records"
      description="Review pending calls and inspect the rule, arguments, decision and tool result.">
      {pending.length > 0 && <Tag tone="amber">{pending.length} pending</Tag>}
      <Refresh busy={loading || busy} onClick={() => {
        void reload(true);
        setRevision((value) => value + 1);
      }} />
    </GovernanceHeading>
    <div className={css.filters}>
      <Field label="Decision">
        <Select label="Decision" value={status} onValueChange={setStatus} options={statuses} />
      </Field>
      <Field label="Search decisions">
        <Input value={query} maxLength={200} placeholder="Tool, agent, rule or task…"
          onChange={(event) => setQuery(event.target.value)} />
      </Field>
      {(status !== "all" || query) && <Button onClick={() => { setStatus("all"); setQuery(""); }}>Reset filters</Button>}
    </div>
    <ErrorMessage message={error} />
    {pending.length > 0 && <section className={css.panel} aria-label="Pending requests">
      <div className={css.sectionHead} data-highlight="true">
        <span className={css.inline}><ShieldAlert size={16} /> Pending requests ({pending.length})</span>
        <small>Agent execution is waiting for a decision</small>
      </div>
      <ApprovalTable rows={pending} label="Pending requests" {...actions} />
    </section>}
    <ApprovalHistory key={status + ":" + search} status={status} search={search} revision={revision} {...actions} />
  </div>;
}

function ApprovalHistory({ status, search, revision, ...actions }: TableActions & {
  status: string; search: string; revision: number;
}) {
  const [size, setSize] = useState(20);
  const query = (status === "all" ? "" : "&status=" + status) + "&q=" + encodeURIComponent(search);
  return <ApprovalHistoryPage key={size} query={query} revision={revision} size={size} setSize={setSize} {...actions} />;
}

function ApprovalHistoryPage({ query, revision, size, setSize, ...actions }: TableActions & {
  query: string; revision: number; size: number; setSize: (size: number) => void;
}) {
  const history = useCursorPage<InterceptApproval>(path + "/history", query, size, revision);
  return <section className={css.panel} aria-label="Decision history">
    <div className={css.sectionHead}>Decision history</div>
    <ErrorMessage message={history.error} />
    {history.rows.length ? <ApprovalTable rows={history.rows} label="Decision history" {...actions} /> :
      <GovernanceEmpty icon={<ClipboardList />}
        title={history.loading ? "Loading decisions…" : history.error ? "Decision history unavailable" : "No matching decisions"} />}
    <CursorPager {...history}>
      <Select label="Decisions per page" value={String(size)} onValueChange={(value) => setSize(Number(value))}
        options={[10, 20, 50].map((value) => ({ value: String(value), label: value + " / page" }))} />
    </CursorPager>
  </section>;
}

function ApprovalTable({ rows, label, open, onOpen, decide, busy }: TableActions & {
  rows: InterceptApproval[]; label: string;
}) {
  const prefix = useId();
  const headers = ["Details", "#", "Tool", "Origin", "Matched rule", "Status", "Requested", "Decided"];
  return <GovernanceTable label={label} headers={headers}>
    {rows.map((record) => {
      const expanded = open === record.id;
      const panel = prefix + record.id;
      const toggle = () => onOpen(expanded ? null : record.id);
      return <Fragment key={record.id}>
        <tr data-expandable="true" data-expanded={expanded} onClick={toggle}>
          <td><button type="button" className={css.iconButton} onClick={(event) => { event.stopPropagation(); toggle(); }}
            aria-expanded={expanded} aria-controls={expanded ? panel : undefined}
            aria-label={(expanded ? "Collapse" : "Expand") + " approval #" + record.id}>
            {expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
          </button></td>
          <td className={css.muted}>{record.id}</td>
          <td><code>{record.tool_name}</code></td>
          <td>
            <span>{record.task_id ? "Task #" + record.task_id : "System"}</span>
            <br /><small className={css.muted}>{record.agent}</small>
          </td>
          <td>{record.rule_name}</td>
          <td><Tag tone={tones[record.status]}>{labels[record.status]}</Tag></td>
          <td className={css.muted}>{dateTime(record.created_at)}</td>
          <td className={css.muted}>{record.decided_at ? dateTime(record.decided_at) : "—"}</td>
        </tr>
        {expanded && <tr><td colSpan={headers.length} data-detail="true">
          <ApprovalDetail id={panel} record={record} busy={busy} decide={decide} />
        </td></tr>}
      </Fragment>;
    })}
  </GovernanceTable>;
}

function ApprovalDetail({ id, record, busy, decide }: {
  id: string; record: InterceptApproval; busy: boolean; decide: Decide;
}) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const request = new AbortController();
    let timer: number | undefined;
    async function read(retries: number) {
      try {
        const next = await systemRequest<Detail>(path + "/" + record.id, { signal: request.signal });
        if (request.signal.aborted) return;
        setDetail(next);
        setError(null);
        if (next.effective_action === "allow" && !next.tool_result_status && retries > 0) {
          timer = window.setTimeout(() => void read(retries - 1), 900);
        }
      } catch (error) {
        if (!request.signal.aborted) setError((error as Error).message);
      }
    }
    void read(5);
    return () => { request.abort(); window.clearTimeout(timer); };
  }, [record.id, record.status]);

  const actionable = detail?.status === "pending" && record.status === "pending"
    && (!record.deadline || Date.parse(record.deadline) > Date.now());
  const match = detail?.rule_snapshot;
  return <section className={css.detail} id={id} aria-label={"Approval #" + record.id + " details"}>
    <div className={css.inline}>
      <Tag>Rule</Tag><strong>{record.rule_name}</strong>
      {match && <Tag>{match.action} · priority {match.priority}</Tag>}
      {record.effective_action && <Tag>Decision {record.effective_action}</Tag>}
    </div>
    <p>{record.message}</p>
    {match && <div><h3>{match.match_target === "tool_name" ? "Tool name" : "Tool input"} · {match.match_type === "regex" ? "Regex" : "Contains"}</h3>
      <code className={css.pattern} title={match.pattern}>{match.pattern}</code></div>}
    {record.deadline && <p className={css.muted}>Approval deadline {dateTime(record.deadline)}</p>}
    <ErrorMessage message={error} />
    {detail ? <>
      <div><h3>Tool input</h3><pre>{prettyJSON(detail.tool_input)}</pre></div>
      {record.status !== "pending" && <div>
        <h3>Tool result {detail.tool_result_status && <Tag>{detail.tool_result_status}</Tag>}</h3>
        {detail.tool_result !== null ? <pre>{prettyJSON(detail.tool_result)}</pre> :
          <p className={css.muted}>{record.effective_action === "deny" ? "Execution blocked." : "No tool result recorded."}</p>}
      </div>}
    </> : !error && <p role="status">Loading tool input…</p>}
    <div className={css.actions}>
      {actionable && <>
        <Button variant="danger" disabled={busy} onClick={() => decide(record, "deny")}>Deny</Button>
        <Button variant="primary" disabled={busy} onClick={() => decide(record, "allow")}>Approve</Button>
      </>}
      {record.rule_id && <Link href="/system/interception" className={styles.textButton}>Interception rules</Link>}
    </div>
  </section>;
}
