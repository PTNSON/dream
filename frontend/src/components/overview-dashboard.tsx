"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import type { Icon } from "@phosphor-icons/react/lib";
import { StackIcon } from "@phosphor-icons/react/dist/csr/Stack";
import { FlagPennantIcon } from "@phosphor-icons/react/dist/csr/FlagPennant";
import { CubeFocusIcon } from "@phosphor-icons/react/dist/csr/CubeFocus";
import { ArrowsDownUpIcon } from "@phosphor-icons/react/dist/csr/ArrowsDownUp";
import { LightningIcon } from "@phosphor-icons/react/dist/csr/Lightning";
import { PulseIcon } from "@phosphor-icons/react/dist/csr/Pulse";
import { ShieldCheckIcon } from "@phosphor-icons/react/dist/csr/ShieldCheck";
import { ArrowUpRightIcon } from "@phosphor-icons/react/dist/csr/ArrowUpRight";
import type { Overview, TokenCounts } from "@/lib/overview-types";
import { AppSidebar } from "./app-sidebar";
import { Card, CardContent, CardHeader } from "./ui/card";
import { SeverityBadge } from "./severity-badge";
import { ArrowClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowClockwise";
import { DashboardButton, DashboardFilters, DashboardSearch, DashboardSelect } from "./ui/dashboard-controls";
import { TokenChart, tokenColors } from "./overview-token-chart";
import styles from "./overview-dashboard.module.css";

const severityColors: Record<string, string> = { critical: "#ba2222", high: "#d54c14", medium: "#946000", low: "#2460aa", info: "#525252", unrated: "#525252" };
const assetNames: Record<string, string> = { endpoint: "Endpoint", subdomain: "Subdomain", service: "Service", ip: "IP", root_domain: "Root domain" };
const assetColors: Record<string, string> = { endpoint: "#00a776", subdomain: "#4169bf", service: "#079db2", ip: "#b87511", root_domain: "#bd4b61" };
const states: Record<string, string> = { ready: "Ready", queued: "Queued", running: "Running", paused: "Paused", pausing: "Pausing", stopping: "Stopping", achieved: "Completed", failed: "Failed", stopped: "Stopped", stalled: "Stalled", timeout: "Timed out", interrupted: "Interrupted" };
const periods = [{ days: 7, label: "7 days" }, { days: 30, label: "30 days" }, { days: 90, label: "3 months" }, { days: 180, label: "6 months" }, { days: 365, label: "1 year" }];

function number(value: number | undefined | null, compact = false) {
  if (value === undefined || value === null) return "—";
  return new Intl.NumberFormat("en-US", compact && value >= 10000 ? { notation: "compact", maximumFractionDigits: 1 } : {}).format(value);
}
function stamp(value: string) {
  return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Ho_Chi_Minh" }).format(new Date(value));
}
function relative(value: string) {
  const seconds = Math.max(0, (Date.now() - new Date(value).getTime()) / 1000);
  if (!Number.isFinite(seconds)) return "—";
  if (seconds < 60) return "Just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}
function total(counts: TokenCounts | undefined) { return counts ? counts.input_tokens + counts.output_tokens : undefined; }
function Empty({ children }: { children: React.ReactNode }) { return <div className={styles.empty}>{children}</div>; }
function PanelLink({ href, children }: { href: string; children: React.ReactNode }) {
  return <Link className={styles.panelLink} href={href}>{children}<ArrowUpRightIcon size={12} weight="bold" aria-hidden="true" focusable="false" /></Link>;
}
function Metric({ icon: Icon, label, value, children }: { icon: Icon; label: string; value: React.ReactNode; children: React.ReactNode }) {
  return <Card className={styles.metric} data-dashboard-metric>
    <CardHeader className={`space-y-0 p-0 ${styles.metricHeader}`}>
      <div className={styles.metricLabel}><Icon size={13} weight="bold" aria-hidden="true" focusable="false" />{label}</div>
      <div className={styles.metricValue}>{value}</div>
    </CardHeader>
    <CardContent className={`p-0 ${styles.metricNote}`}>{children}</CardContent>
  </Card>;
}

export function OverviewDashboard() {
  const [data, setData] = useState<Overview | null>(null);
  const [days, setDays] = useState(30);
  const [reload, setReload] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [model, setModel] = useState("all");
  const [eventKind, setEventKind] = useState("all");
  const [taskState, setTaskState] = useState("all");
  const [query, setQuery] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    fetch(`/api/overview?days=${days}`, { cache: "no-store", signal: controller.signal })
      .then(async response => { const body = await response.json(); if (!response.ok) throw new Error(body.detail || "Could not load the dashboard."); return body as Overview; })
      .then(next => { if (!controller.signal.aborted) { setData(next); setError(null); } })
      .catch((cause: unknown) => { if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "Could not load the dashboard."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [days, reload]);
  useEffect(() => { const timer = window.setInterval(() => { if (!document.hidden) setReload(value => value + 1); }, 30000); return () => window.clearInterval(timer); }, []);
  useEffect(() => { if (data && model !== "all" && !data.token_usage.models.some(item => item.model === model)) setModel("all"); }, [data, model]);

  const stats = data?.summary;
  const usage = data?.token_usage;
  const chosen = usage?.models.find(item => item.model === model);
  const counts = model === "all" ? usage?.totals : chosen?.totals;
  const daily = (model === "all" ? usage?.daily : chosen?.daily) ?? [];
  const tokenAvailable = Boolean(usage?.available);
  const cacheRate = counts && counts.input_tokens > 0 ? `${Math.round(counts.cache_read_tokens / counts.input_tokens * 100)}%` : "—";
  const paused = data?.task_states.find(item => item.state === "paused")?.count ?? 0;
  const events = (data?.activity ?? []).filter(event => eventKind === "all" || event.kind === eventKind);
  const tasks = (data?.recent_tasks ?? []).filter(task => (taskState === "all" || task.execution_state === taskState) && `${task.id} ${task.goal}`.toLowerCase().includes(query.toLowerCase().trim()));
  const maxAssets = Math.max(1, ...(data?.asset_types.map(item => item.count) ?? []));
  const maxTraffic = Math.max(1, ...(data?.traffic_status.map(item => item.count) ?? []));

  return <div className={styles.shell}>
    <a className={styles.skip} href="#dashboard-content">Skip to dashboard</a>
    <AppSidebar designPreview={false} collapseOnMobile />
    <div className={styles.main}>
      <header className={styles.topbar}><span>Dashboard</span><div><span className={styles.connection} data-state={error ? "offline" : loading ? "updating" : "connected"}>{loading ? "Updating…" : error ? "API offline" : "Connected"}</span><DashboardButton disabled={loading} onClick={() => setReload(value => value + 1)}><ArrowClockwiseIcon size={15} weight="bold" aria-hidden="true" />Refresh</DashboardButton></div></header>
      <main id="dashboard-content" className={styles.content}>
        <div className={styles.heading}><div><h1>Overview</h1><p>Global system status · Refreshes every 30 seconds</p></div>{data && <span>Updated {stamp(data.generated_at)} · GMT+7</span>}</div>
        {error && <div className={styles.notice} role="status"><strong>{data ? "Showing the last available snapshot. " : "Backend unavailable. "}</strong>{error}</div>}

        <section className={styles.metrics} aria-label="All-time statistics" aria-busy={loading}>
          <Metric icon={StackIcon} label="Active tasks" value={<>{number(stats?.running_tasks)}{data && <span className={styles.denominator}> / {number(stats?.tasks_total)}</span>}</>}>{data ? <><span>Paused <b className={styles.warning}>{paused}</b></span><span>Completed <b className={styles.success}>{number(stats?.completed_tasks)}</b></span></> : "No snapshot"}</Metric>
          <Metric icon={FlagPennantIcon} label="Confirmed findings" value={number(stats?.findings_total)}>{data ? ["critical", "high", "medium", "low"].map(severity => <span key={severity}>{severity[0].toUpperCase() + severity.slice(1)} <b style={{ color: severityColors[severity] }}>{number(data.severity[severity])}</b></span>) : "No snapshot"}</Metric>
          <Metric icon={CubeFocusIcon} label="Asset nodes" value={number(stats?.assets_total)}>Shared across tasks</Metric>
          <Metric icon={ArrowsDownUpIcon} label="Traffic interactions" value={number(stats?.traffic_total)}>{data ? data.system.traffic_capture_configured ? "Saved request / response pairs" : "Capture disabled" : "Capture status unavailable"}</Metric>
          <Metric icon={LightningIcon} label="Token usage" value={number(tokenAvailable ? total(usage?.all_time) : undefined, true)}>{tokenAvailable ? `In ${number(usage?.all_time.input_tokens, true)} · Out ${number(usage?.all_time.output_tokens, true)}` : data ? "Usage not recorded" : "No snapshot"}</Metric>
        </section>

        <section className={styles.panel} aria-labelledby="tokens-title">
          <div className={styles.panelHeader}><h2 id="tokens-title"><LightningIcon size={16} weight="bold" aria-hidden="true" focusable="false" />LLM token usage</h2><DashboardSelect label="Token usage model" value={model} onValueChange={setModel} options={[{ value: "all", label: "All models" }, ...(usage?.models.map(item => ({ value: item.model, label: item.model })) ?? [])]} /></div>
          <div className={styles.tokenToolbar}><div className={styles.legend}><span><i style={{ background: tokenColors.input }} />Input (cache miss)</span><span><i style={{ background: tokenColors.output }} />Output</span><span><i style={{ background: tokenColors.cache }} />Cache read</span></div><DashboardFilters label="Token usage period" value={String(days)} onValueChange={value => setDays(Number(value))} segmented options={periods.map(period => ({ value: String(period.days), label: period.label }))} /></div>
          <div className={styles.tokenBody}>
            <div className={styles.tokenSummary}><span>Total (input + output)</span><strong>{number(tokenAvailable ? total(counts) : undefined, true)}</strong><p>{data ? `${data.period_days}-day window` : "No snapshot available"}</p>
              {[{ label: "Input (cache miss)", value: counts ? Math.max(0, counts.input_tokens - counts.cache_read_tokens) : undefined, color: tokenColors.input }, { label: "Cache hit", value: counts?.cache_read_tokens, color: tokenColors.cache }, { label: "Output", value: counts?.output_tokens, color: tokenColors.output }].map(item => <div className={styles.tokenBreakdown} key={item.label}><div><span>{item.label}</span><b style={{ color: item.color }}>{number(tokenAvailable ? item.value : undefined, true)}</b></div><div className={styles.track}><div style={{ width: `${tokenAvailable && counts && total(counts) ? (item.value ?? 0) / total(counts)! * 100 : 0}%`, background: item.color }} /></div></div>)}
              <div className={styles.cacheRate}><span>Cache hit rate</span><b>{tokenAvailable ? cacheRate : "—"}</b></div>
            </div>
            <TokenChart daily={daily} available={tokenAvailable} connected={Boolean(data)} />
          </div>
          {Boolean(usage?.unmetered_calls) && <div className={styles.panelNote}>{number(usage?.unmetered_calls)} recorded model calls have no token metadata and are excluded from token totals.</div>}
        </section>

        <div className={styles.twoColumns}>
          <section className={styles.panel} aria-labelledby="activity-title"><div className={styles.panelHeader}><h2 id="activity-title"><PulseIcon size={16} weight="bold" aria-hidden="true" focusable="false" />Activity feed</h2><div className={styles.panelHeaderSide}><span>{data ? `${data.activity.length} recent events` : "No snapshot"}</span><PanelLink href="/tasks">View tasks</PanelLink></div></div>
            <div className={styles.eventFilters}><DashboardFilters label="Activity type" value={eventKind} onValueChange={setEventKind} options={[{ value: "all", label: "All activity" }, ...Object.entries(data?.activity_counts ?? {}).map(([kind, count]) => ({ value: kind, label: kind, count }))]} /></div>
            <div className={styles.eventList} tabIndex={0} aria-label="Recent task events">{events.map(event => <div className={styles.event} key={event.id}><div><span className={styles.actor}>{event.actor}</span><strong>{event.kind}</strong><time dateTime={event.created_at}>{relative(event.created_at)}</time></div><p>{event.summary || event.kind}</p><span className={styles.meta}>Task #{event.task_id}</span></div>)}{!events.length && <Empty>{data ? "No matching activity" : "Activity will load when the backend is connected"}</Empty>}</div>
          </section>
          <section className={styles.panel} aria-labelledby="findings-title"><div className={styles.panelHeader}><h2 id="findings-title"><FlagPennantIcon size={16} weight="bold" aria-hidden="true" focusable="false" />Findings</h2><div className={styles.panelHeaderSide}><span>{number(stats?.findings_total)} confirmed</span><PanelLink href="/findings">View all</PanelLink></div></div><div className={styles.findingList} tabIndex={0} aria-label="Newest confirmed findings">{data?.recent_findings.map(finding => <div className={styles.finding} key={finding.id}><SeverityBadge severity={finding.severity} /><div><Link href={`/findings/${finding.id}`} className="hover:underline"><strong>{finding.title}</strong></Link><span className={styles.meta}>{finding.task_goal || `Task #${finding.task_id}`}</span>{finding.detail && <p>{finding.detail}</p>}</div><time dateTime={finding.created_at}>{relative(finding.created_at)}</time></div>)}{!data?.recent_findings.length && <Empty>{data ? "No confirmed findings" : "Findings will load when the backend is connected"}</Empty>}</div></section>
        </div>

        <section className={styles.panel} aria-labelledby="tasks-title"><div className={styles.panelHeader}><h2 id="tasks-title"><StackIcon size={16} weight="bold" aria-hidden="true" focusable="false" />Tasks</h2><div className={styles.taskControls}><DashboardSearch aria-label="Search recent tasks" placeholder="Search tasks" value={query} onChange={event => setQuery(event.target.value)} /><DashboardSelect label="Task status filter" value={taskState} onValueChange={setTaskState} options={[{ value: "all", label: "All statuses" }, ...["running", "queued", "paused", "achieved"].map(state => ({ value: state, label: states[state] }))]} /><span>{data ? `${data.recent_tasks.length} recent` : "No snapshot"}</span><PanelLink href="/tasks">View all</PanelLink></div></div>
          <div className={styles.tableScroll} tabIndex={0} aria-label="Recent tasks table"><table className={styles.table}><thead><tr><th>Tasks</th><th>Status</th><th>Engine</th><th>Target progress</th><th>In flight</th><th>Recent activity</th></tr></thead><tbody>{tasks.map(task => <tr key={task.id}><td><strong title={task.goal}>{task.goal}</strong><span>{task.id}</span></td><td><span className={styles.status} data-state={task.execution_state}>{states[task.execution_state] ?? task.execution_state}</span></td><td>{["running", "pausing", "stopping"].includes(task.execution_state) ? "Running" : "Idle"}</td><td><div className={styles.progress} title={`${task.goals_met} of ${task.goals_total} goals met`}><div><i style={{ width: `${task.goals_total ? task.goals_met / task.goals_total * 100 : 0}%` }} /></div><span>{task.goals_total ? `${task.goals_met}/${task.goals_total}` : "—"}</span></div></td><td>{number(task.in_flight)}</td><td><time dateTime={task.recent_activity}>{relative(task.recent_activity)}</time></td></tr>)}</tbody></table></div>
          {!tasks.length && <Empty>{!data ? "Tasks will load when the backend is connected" : query || taskState !== "all" ? "No recent tasks match this filter" : "No tasks yet"}</Empty>}
        </section>

        <div className={styles.threeColumns}>
          <section className={styles.panel} aria-labelledby="assets-title"><div className={styles.panelHeader}><h2 id="assets-title"><CubeFocusIcon size={16} weight="bold" aria-hidden="true" focusable="false" />Asset distribution</h2><span>By type</span></div><div className={styles.distribution}>{(data?.asset_types ?? []).map(asset => <div className={styles.distributionRow} key={asset.type}><span>{assetNames[asset.type] ?? asset.type}</span><div className={styles.track}><div style={{ width: `${asset.count / maxAssets * 100}%`, background: assetColors[asset.type] ?? "#525252" }} /></div><b>{number(asset.count)}</b></div>)}{!data?.asset_types.length && <Empty>{data ? "No asset nodes yet" : "Asset data unavailable"}</Empty>}</div><div className={styles.panelFoot}>Total {number(stats?.assets_total)} nodes</div></section>
          <section className={styles.panel} aria-labelledby="traffic-title"><div className={styles.panelHeader}><h2 id="traffic-title"><ArrowsDownUpIcon size={16} weight="bold" aria-hidden="true" focusable="false" />Traffic status codes</h2><span>{number(stats?.traffic_total)} requests</span></div><div className={styles.distribution}>{(data?.traffic_status ?? []).map(status => <div className={styles.distributionRow} key={status.label}><span>{status.label}</span><div className={styles.track}><div style={{ width: `${status.count / maxTraffic * 100}%`, background: status.label === "2xx" ? "#00a776" : status.label === "5xx" ? "#ba2222" : "#2864d6" }} /></div><b>{number(status.count)}</b></div>)}{!data?.traffic_status.length && <Empty>{data ? "No traffic data yet" : "Traffic data unavailable"}</Empty>}</div></section>
          <section className={styles.panel} aria-labelledby="system-title"><div className={styles.panelHeader}><h2 id="system-title"><ShieldCheckIcon size={16} weight="bold" aria-hidden="true" focusable="false" />System status</h2></div><div className={styles.systemRows}><div><span>LLM profiles</span><strong>{data ? data.system.profiles_configured ? `Configured (${data.system.profile_count})` : "Not configured" : "Unavailable"}</strong></div><div><span>Traffic capture</span><strong>{data ? data.system.traffic_capture_configured ? "Enabled in config" : "Off" : "Unavailable"}</strong></div><div><span>Worker model</span><strong title={data?.system.default_model}>{data?.system.default_model ?? "Unavailable"}</strong></div></div><div className={styles.approvals}>{data?.system.approvals_available ? `${number(data.system.pending_approvals)} actions awaiting approval` : "Approval queue not connected"}</div></section>
        </div>
      </main>
    </div>
  </div>;
}
