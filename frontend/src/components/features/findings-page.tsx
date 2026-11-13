"use client";

import { useDeferredValue, useState, type FormEvent } from "react";
import * as Tabs from "@radix-ui/react-tabs";
import { Bug, CircleCheck, Download, Flag, ShieldAlert, TriangleAlert } from "lucide-react";
import { systemRequest } from "@/lib/system-client";
import { DashboardFilters, DashboardSearch } from "../ui/dashboard-controls";
import { Button, ErrorMessage, Field, FormFooter, Refresh, Select, Sheet } from "../system/system-ui";
import { GovernanceHeading } from "../system/governance-ui";
import { FindingsGroups, FindingsResults } from "./findings-table";
import { assetQuery, FindingsAssetView, type AssetScope } from "./findings-asset-tree";
import { findingsPath, severities, useFindingRead, type FindingMeta, type FindingPage, type FindingRow } from "./findings-data";
import system from "../system/system.module.css";
import shared from "../system/governance.module.css";
import css from "./findings.module.css";

const views = [{ key: "list", label: "List" }, { key: "task", label: "By task" }, { key: "asset", label: "By asset" }];
const initialFilters = { severity: "all", state: "all", task: "all", category: "all", order: "severity" };
const titleCase = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);
const severityOptions = ["all", ...severities].map((value) => ({ value, label: titleCase(value) }));

export function FindingsPage() {
  const [view, setView] = useState("list");
  const [filters, setFilters] = useState(initialFilters);
  const [search, setSearch] = useState("");
  const [scope, setScope] = useState<AssetScope>(null);
  const [selected, setSelected] = useState<Map<string, FindingRow>>(() => new Map());
  const [revision, setRevision] = useState(0);
  const [exporting, setExporting] = useState(false);
  const meta = useFindingRead<FindingMeta>("findings/meta", revision);
  const keyword = useDeferredValue(search.trim());
  const params = new URLSearchParams({ order: filters.order });
  if (keyword) params.set("q", keyword);
  if (filters.severity !== "all") params.set("severity", filters.severity);
  if (filters.state !== "all") params.set("state", filters.state);
  if (filters.task !== "all") params.set("task_id", filters.task);
  if (filters.category !== "all") params.set("category", filters.category.slice(2));
  const query = params.toString();
  const exportQuery = view === "asset" ? assetQuery(query, scope) : query;
  const active = keyword || Object.entries(filters).some(([key, value]) => initialFilters[key as keyof typeof filters] !== value);

  function filter<K extends keyof typeof filters>(key: K, value: (typeof filters)[K]) {
    setFilters((previous) => ({ ...previous, [key]: value }));
  }

  function onSelect(rows: FindingRow[], checked: boolean) {
    setSelected((previous) => {
      const next = new Map(previous);
      for (const row of rows) {
        if (checked) next.set(row.id, row); else next.delete(row.id);
      }
      return next;
    });
  }
  const selection = { selected, onSelect };
  const stats = [
    { label: "Total findings", value: meta.data?.total, icon: Bug },
    { label: "Confirmed", value: meta.data?.state.confirmed, icon: CircleCheck },
    { label: "Critical", value: meta.data?.severity.critical, icon: ShieldAlert, severity: "critical" },
    { label: "High", value: meta.data?.severity.high, icon: TriangleAlert, severity: "high" },
    { label: "Medium", value: meta.data?.severity.medium, icon: Flag, severity: "medium" },
    { label: "Low", value: meta.data?.severity.low, icon: Flag, severity: "low" },
  ];

  return <Tabs.Root className={shared.page} value={view} onValueChange={setView}>
    <div className={css.top}>
      <GovernanceHeading title="Findings" description="Review findings across tasks and trace them back to affected assets and saved evidence." />
      <Tabs.List className={css.tabs} aria-label="Findings view">
        {views.map(({ key, label }) => <Tabs.Trigger value={key} key={key}>{label}</Tabs.Trigger>)}
      </Tabs.List>
    </div>
    <ErrorMessage message={meta.error} />
    <div className={css.stats} aria-label="Finding totals">
      {stats.map(({ label, value, icon: Icon, severity }) => <div key={label}
        className={shared.panel + " " + css.stat} data-severity={severity}>
        <span>{label}</span><strong><Icon size={19} aria-hidden="true" />{value?.toLocaleString() ?? "—"}</strong>
      </div>)}
    </div>
    <div className={css.controls}>
      <DashboardSearch aria-label="Search findings" placeholder="Search findings…" maxLength={200}
        value={search} onChange={(event) => setSearch(event.target.value)} />
      <DashboardFilters label="Severity" value={filters.severity}
        onValueChange={(value) => filter("severity", value)} options={severityOptions} segmented />
      <Select label="Finding status" value={filters.state} onValueChange={(value) => filter("state", value)}
        options={[
          { value: "all", label: "All statuses" }, { value: "confirmed", label: "Confirmed" },
          { value: "dismissed", label: "Dismissed" },
        ]} />
      <Select label="Finding category" value={filters.category} onValueChange={(value) => filter("category", value)}
        options={[{ value: "all", label: "All categories" }, ...(meta.data?.categories ?? []).map((category) => ({
          value: "c:" + category, label: category || "Unclassified",
        }))]} />
      <Select label="Task" value={filters.task} onValueChange={(value) => filter("task", value)}
        options={[{ value: "all", label: "All tasks" }, ...(meta.data?.tasks ?? []).map((task) => ({
          value: task.id, label: "#" + task.id + " · " + (task.goal || "Task").slice(0, 74),
        }))]} />
      <Select label="Sort findings" value={filters.order} onValueChange={(value) => filter("order", value)}
        options={[{ value: "severity", label: "Severity first" }, { value: "latest", label: "Newest first" }]} />
      {active && <Button onClick={() => { setFilters(initialFilters); setSearch(""); }}>Reset filters</Button>}
      <div className={css.actions}>
        {selected.size > 0 && <Button onClick={() => setSelected(new Map())} title="Clear selection">{selected.size} selected · Clear</Button>}
        <Refresh busy={meta.loading} onClick={() => setRevision((value) => value + 1)} />
        <Button onClick={() => setExporting(true)}><Download size={14} /> Export</Button>
      </div>
    </div>
    <Tabs.Content value="list">
      <FindingsResults key={query} query={query} revision={revision} selection={selection} />
    </Tabs.Content>
    <Tabs.Content value="task">
      <FindingsGroups key={query} query={query} revision={revision} selection={selection} />
    </Tabs.Content>
    <Tabs.Content value="asset">
      <FindingsAssetView query={query} revision={revision} selection={selection} scope={scope} onScope={setScope} />
    </Tabs.Content>
    {exporting && <ExportFindings query={exportQuery} selected={[...selected.values()]} onClose={() => setExporting(false)} />}
  </Tabs.Root>;
}

function ExportFindings({ query, selected, onClose }: {
  query: string; selected: FindingRow[]; onClose: () => void;
}) {
  const [format, setFormat] = useState("csv");
  const [scope, setScope] = useState(selected.length ? "selected" : "filtered");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const rows = scope === "selected" ? selected :
        (await systemRequest<FindingPage<FindingRow>>(findingsPath("findings/export", scope === "all" ? "" : query))).items;
      const items = rows.map((row) => ({
        id: row.id, title: row.title, severity: row.severity, status: row.state, category: row.category,
        task_id: row.task_id, task: row.task_goal, assets: row.assets.map(({ label }) => label).join(" | "),
        created_at: row.created_at,
      }));
      const fields = ["id", "title", "severity", "status", "category", "task_id", "task", "assets", "created_at"] as const;
      const text = format === "json" ? JSON.stringify(items, null, 2) :
        [fields.join(","), ...items.map((row) => fields.map((field) => csvCell(row[field])).join(","))].join("\r\n");
      const file = URL.createObjectURL(new Blob([text], { type: format === "json" ? "application/json" : "text/csv;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = file;
      link.download = "dream-findings." + format;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(file), 1000);
      onClose();
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <Sheet compact open pending={busy} onClose={onClose} title="Export findings"
    description="Download finding metadata for review and triage.">
    <form className={system.editor} onSubmit={submit}>
      <div className={system.editorBody}>
        <Field label="Records">
          <Select label="Records" value={scope} onValueChange={setScope} options={[
            ...(selected.length ? [{ value: "selected", label: selected.length + " selected" }] : []),
            { value: "filtered", label: "Current filters" }, { value: "all", label: "All findings" },
          ]} />
        </Field>
        <Field label="Format">
          <Select label="Format" value={format} onValueChange={setFormat} options={[
            { value: "csv", label: "CSV" }, { value: "json", label: "JSON" },
          ]} />
        </Field>
        <ErrorMessage message={error} />
      </div>
      <FormFooter pending={busy} onCancel={onClose} label="Download" />
    </form>
  </Sheet>;
}

function csvCell(value: string) {
  const safe = /^[\t\r\n]|^\s*[=+@-]/.test(value) ? "'" + value : value;
  return '"' + safe.replaceAll('"', '""') + '"';
}
