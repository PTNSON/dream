"use client";

import { useCallback, useEffect, useState } from "react";
import * as Tabs from "@radix-ui/react-tabs";
import { Building2, Download, RefreshCw, Trash2 } from "lucide-react";
import { systemRequest } from "@/lib/system-client";
import { dateTime } from "@/lib/task-types";
import { ErrorMessage, Select, Sheet, Tag } from "../system/system-ui";
import styles from "../system/system.module.css";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { TabsList } from "../ui/tabs";
import {
  AssetSearch, AssetTable, AssetTypeTabs, InventoryTable, inventoryChip, tableCell, useAssetInventory,
  type Asset, type AssetType, type ReadAssets,
} from "./asset-inventory";

type Company = { id: string; name: string; assets_total: number; scope: { id: string; kind: string; value: string }[] };
type AssetDetail = Asset & { payload: Record<string, unknown> | null; parents: number; children: number };
type AssetNeighbors = { nodes: Asset[] };
type AssetTaskRef = { id: string; goal: string; status: string };
type CompanyAction = { mode: "add" } | { mode: "edit" | "append" | "delete"; id: string };

const readAssets: ReadAssets = (query, signal) => systemRequest("assets/list?" + query, { signal });

export function AssetsPage() {
  const [tab, setTab] = useState<AssetType | "company">("company");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Asset | null>(null);
  const [companies, setCompanies] = useState<Company[] | null>(null);
  const [companyError, setCompanyError] = useState<string | null>(null);
  const [companyLoading, setCompanyLoading] = useState(true);
  const [editor, setEditor] = useState<CompanyAction | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const type = tab === "company" ? null : tab;
  const inventory = useAssetInventory(readAssets, type, query);

  const reloadCompanies = useCallback(async (signal?: AbortSignal) => {
    setCompanyLoading(true);
    try {
      const rows = await systemRequest<Company[]>("companies", { signal });
      if (signal?.aborted) return;
      setCompanies(rows);
      setCompanyError(null);
    } catch (cause) {
      if (!signal?.aborted) setCompanyError((cause as Error).message);
    } finally {
      if (!signal?.aborted) setCompanyLoading(false);
    }
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    void reloadCompanies(controller.signal);
    return () => controller.abort();
  }, [reloadCompanies]);

  function refresh() {
    inventory.reload();
    void reloadCompanies();
  }

  async function exportAssets(format: "csv" | "json") {
    if (!type || exporting) return;
    setExporting(true);
    setExportError(null);
    try {
      const assets: Asset[] = [];
      let cursor: string | null = "0";
      while (cursor !== null) {
        const result = await readAssets(new URLSearchParams({ type, q: query.trim(), limit: "500", after_id: cursor }).toString());
        assets.push(...result.assets);
        cursor = result.next_after_id;
      }
      const csvCell = (value: string) => {
        const literal = /^[\s]*[=+@-]|^[\t\r\n]/.test(value) ? "'" + value : value;
        return '"' + literal.replaceAll('"', '""') + '"';
      };
      const csv = [
        "id,type,asset,canonical_key,company,last_seen",
        ...assets.map((asset) => [asset.id, asset.type, asset.label, asset.canonical_key, asset.company_name ?? "", asset.last_seen ?? ""].map(csvCell).join(",")),
      ].join("\r\n");
      const href = URL.createObjectURL(new Blob([format === "csv" ? csv : JSON.stringify(assets, null, 2)], {
        type: format === "csv" ? "text/csv;charset=utf-8" : "application/json",
      }));
      const link = document.createElement("a");
      link.href = href;
      link.download = "dream-assets-" + type + "." + format;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(href), 1000);
    } catch (cause) {
      setExportError((cause as Error).message);
    } finally {
      setExporting(false);
    }
  }

  const total = inventory.counts && Object.values(inventory.counts).reduce((sum, count) => sum + count, 0);
  const activeCompany = editor && "id" in editor ? companies?.find((company) => company.id === editor.id) : undefined;

  return (
    <section className="flex h-[calc(100svh-7rem)] min-h-[25rem] min-w-0 flex-col gap-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold tracking-tight">Assets</h1>
        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          <span className="text-sm tabular-nums text-muted-foreground">{total === null ? "—" : "Total " + total + " assets"}</span>
          {(["csv", "json"] as const).map((format) => (
            <Button key={format} size="sm" variant="outline" onClick={() => void exportAssets(format)} disabled={!type || exporting || inventory.loading}>
              <Download /> {format.toUpperCase()}
            </Button>
          ))}
          <Button size="sm" variant="outline" onClick={refresh} disabled={inventory.loading || companyLoading}>
            <RefreshCw /> Refresh
          </Button>
          <Button size="sm" onClick={() => setEditor({ mode: "add" })}><Building2 /> Add company</Button>
        </div>
      </header>
      <ErrorMessage message={exportError ?? inventory.error ?? companyError} />
      <Tabs.Root
        value={tab}
        onValueChange={(next) => {
          setTab(next as typeof tab);
          setQuery("");
          setExportError(null);
          inventory.reset();
        }}
        className="flex min-h-0 flex-1 flex-col gap-3"
      >
        <TabsList aria-label="Asset categories">
          <AssetTypeTabs counts={inventory.counts} companyCount={companies?.length ?? 0} />
        </TabsList>
        <Tabs.Content value="company" className="flex min-h-0 flex-1 flex-col outline-none data-[state=inactive]:hidden">
          <InventoryTable label="Companies" headings={["Companies", "Asset count", "Asset scope", "Actions"]}
            columnClasses={["w-1/5", "w-24", "", "w-44"]} className="flex-1"
            empty={companies?.length ? undefined : companyError ? "Companies unavailable." : companyLoading ? "Loading companies…" : "No companies yet."}>
            {companies?.map((company) => (
              <tr key={company.id} className="border-b transition-colors hover:bg-muted/50">
                <td className={tableCell}>
                  <div className="flex min-w-0 items-center gap-2 font-medium">
                    <span aria-hidden="true" className="grid size-7 shrink-0 place-items-center rounded-full border bg-muted text-xs font-normal text-muted-foreground">
                      {Array.from(company.name)[0]?.toUpperCase()}
                    </span>
                    <span className="min-w-0 truncate" title={company.name}>{company.name}</span>
                  </div>
                </td>
                <td className={tableCell + " text-right tabular-nums"}>{company.assets_total}</td>
                <td className={tableCell}>
                  <div className="flex flex-wrap gap-1">
                    {company.scope.map((rule) => <span key={rule.id} className={inventoryChip + " max-w-full break-all"} title={rule.kind}>{rule.value}</span>)}
                    {!company.scope.length && <span className="text-xs text-muted-foreground">—</span>}
                  </div>
                </td>
                <td className={tableCell + " text-right"}>
                  <div className="flex items-center justify-end gap-1.5">
                    <Button size="sm" variant="outline" aria-label={"Edit " + company.name} onClick={() => setEditor({ mode: "edit", id: company.id })}>Edit</Button>
                    <Button size="sm" variant="outline" aria-label={"Append scope to " + company.name} onClick={() => setEditor({ mode: "append", id: company.id })}>Append</Button>
                    <Button size="icon-sm" variant="ghost" className="text-muted-foreground hover:text-red-600" aria-label={"Delete " + company.name} onClick={() => setEditor({ mode: "delete", id: company.id })}><Trash2 /></Button>
                  </div>
                </td>
              </tr>
            ))}
          </InventoryTable>
        </Tabs.Content>
        {type && (
          <Tabs.Content key={type} value={type} className="flex min-h-0 flex-1 flex-col gap-2 outline-none">
            <AssetSearch label="Search assets" value={query} onChange={(value) => { setQuery(value); inventory.reset(); }} />
            <AssetTable label="Assets" type={type} inventory={inventory} showCompany onInspect={setSelected} className="flex-1" />
          </Tabs.Content>
        )}
      </Tabs.Root>
      {selected && <AssetDetails key={selected.id} selected={selected} companies={companies ?? []} onClose={() => setSelected(null)} onChanged={refresh} />}
      {editor && (editor.mode === "add" || activeCompany) && (
        <CompanyEditor action={editor} company={activeCompany} onClose={() => setEditor(null)} onChanged={refresh} />
      )}
    </section>
  );
}

function CompanyEditor({ action, company, onClose, onChanged }: {
  action: CompanyAction; company?: Company; onClose: () => void; onChanged: () => void;
}) {
  const [name, setName] = useState(company?.name ?? "");
  const [scope, setScope] = useState(company?.scope ?? []);
  const [kind, setKind] = useState("root_domain");
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const path = company ? "companies/" + company.id : "companies";

  async function mutate(target: string, method: "POST" | "PUT" | "DELETE", body?: unknown, done = onClose) {
    setBusy(true);
    setError(null);
    try {
      await systemRequest(target, { method, body: body === undefined ? undefined : JSON.stringify(body) });
      onChanged();
      done();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const nameForm = action.mode === "add" || action.mode === "edit";
  const title = action.mode === "add" ? "Add company" : action.mode === "edit" ? "Edit company" : action.mode === "append" ? "Append asset scope" : "Delete company";
  return (
    <Sheet open pending={busy} compact onClose={onClose} title={title}
      description={action.mode === "delete" ? "Remove " + company?.name + " from Assets?" : company?.name ?? "Add an organization to your asset inventory."}>
      <div className="flex flex-col gap-4">
        <ErrorMessage message={error} />
        {nameForm && (
          <form className="flex flex-col gap-3" onSubmit={(event) => {
            event.preventDefault();
            if (name.trim()) void mutate(path, action.mode === "add" ? "POST" : "PUT", { name: name.trim() });
          }}>
            <label className="flex flex-col gap-1.5 text-sm font-medium">Company name
              <Input value={name} maxLength={200} onChange={(event) => setName(event.target.value)} required disabled={busy} />
            </label>
            <Button size="sm" className="self-end" type="submit" disabled={busy || !name.trim()}>Save</Button>
          </form>
        )}
        {action.mode === "edit" && scope.length > 0 && (
          <div className="flex flex-col gap-2 border-t pt-4">
            <h3 className="text-sm font-medium">Asset scope</h3>
            {scope.map((rule) => (
              <div key={rule.id} className="flex items-center justify-between gap-2 rounded-lg border px-2 py-1.5">
                <span className="break-all text-sm">{rule.value}</span>
                <Button size="icon-sm" variant="ghost" disabled={busy} aria-label={"Remove scope " + rule.value}
                  onClick={() => void mutate(path + "/scope/" + rule.id, "DELETE", undefined, () => setScope((rows) => rows.filter((row) => row.id !== rule.id)))}><Trash2 /></Button>
              </div>
            ))}
          </div>
        )}
        {action.mode === "append" && (
          <form className="flex flex-col gap-3" onSubmit={(event) => {
            event.preventDefault();
            if (value.trim()) void mutate(path + "/scope", "POST", { kind, value: value.trim() });
          }}>
            <Select label="Scope type" value={kind} onValueChange={setKind}
              options={[{ value: "root_domain", label: "Root domain" }, { value: "subdomain", label: "Subdomain" }, { value: "ip", label: "IP" }, { value: "cidr", label: "CIDR" }]} />
            <Input aria-label="Scope value" value={value} maxLength={2000} onChange={(event) => setValue(event.target.value)}
              placeholder="example.com or 192.0.2.0/24" required disabled={busy} />
            <Button size="sm" className="self-end" type="submit" disabled={busy || !value.trim()}>Append scope</Button>
          </form>
        )}
        {action.mode === "delete" && (
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="outline" onClick={onClose} disabled={busy}>Cancel</Button>
            <Button size="sm" variant="destructive" onClick={() => void mutate(path, "DELETE")} disabled={busy}>Delete company</Button>
          </div>
        )}
      </div>
    </Sheet>
  );
}

function AssetDetails({ selected, companies, onClose, onChanged }: {
  selected: Asset; companies: Company[]; onClose: () => void; onChanged: () => void;
}) {
  const [detail, setDetail] = useState<AssetDetail | null>(null);
  const [neighbors, setNeighbors] = useState<AssetNeighbors | null>(null);
  const [tasks, setTasks] = useState<AssetTaskRef[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    const asset = "assets/" + selected.id;
    void Promise.all([
      systemRequest<AssetDetail>(asset, options),
      systemRequest<AssetNeighbors>(asset + "/neighbors?direction=children", options),
      systemRequest<{ tasks: AssetTaskRef[] }>(asset + "/tasks", options),
    ]).then(([next, children, refs]) => {
      if (controller.signal.aborted) return;
      setDetail(next);
      setNeighbors(children);
      setTasks(refs.tasks);
    }).catch((cause) => {
      if (!controller.signal.aborted) setError((cause as Error).message);
    });
    return () => controller.abort();
  }, [selected.id]);

  async function assign(id: string) {
    if (!detail || saving) return;
    setSaving(true);
    setError(null);
    try {
      const companyId = id === "none" ? null : id;
      await systemRequest("assets/" + selected.id + "/company", { method: "PUT", body: JSON.stringify({ company_id: companyId }) });
      setDetail(await systemRequest<AssetDetail>("assets/" + selected.id));
      onChanged();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Sheet open pending={saving} onClose={onClose} title={selected.label} description="Asset details and task references">
      <ErrorMessage message={error} />
      {!detail && !error && <p className="text-sm text-muted-foreground">Loading asset…</p>}
      {detail && <div className={styles.editorBody}>
        <div className={styles.cardMeta}>
          <Tag>{detail.type.replaceAll("_", " ")}</Tag>
          <span>Created {dateTime(detail.created_at)}</span>
          <span>Last seen {dateTime(detail.last_seen)}</span>
          <span>{detail.parents} parents · {detail.children} children</span>
        </div>
        <h3 className={styles.formSection}>Canonical key</h3>
        <pre className={styles.code}>{detail.canonical_key}</pre>
        <div className={styles.field}>
          <Select label="Company" value={String(detail.company_id ?? "none")} onValueChange={(value) => void assign(value)}
            options={[{ value: "none", label: "Unassigned" }, ...companies.map((company) => ({ value: company.id, label: company.name }))]} />
          {detail.company_source && <span className={styles.muted}>Assigned by {detail.company_source}</span>}
        </div>
        {detail.payload && Object.keys(detail.payload).some((key) => !["url", "domain", "ip"].includes(key)) && <>
          <h3 className={styles.formSection}>Payload</h3>
          <pre className={styles.code}>{JSON.stringify(detail.payload, null, 2)}</pre>
        </>}
        <h3 className={styles.formSection}>Children</h3>
        {neighbors?.nodes.length ? <div className={styles.bindingList}>
          {neighbors.nodes.map((child) => <div className={styles.bindingRow} key={child.id}>
            <div><label>{child.label}</label><p className={styles.mono}>{child.canonical_key}</p></div>
            <Tag>{child.type.replaceAll("_", " ")}</Tag>
          </div>)}
        </div> : <p className={styles.muted}>No child assets recorded.</p>}
        <h3 className={styles.formSection}>Tasks ({tasks.length})</h3>
        {tasks.length ? <div className={styles.recentList}>
          {tasks.map((task) => <div className={styles.historyRow} key={task.id}><strong>#{task.id} {task.goal}</strong><span>{task.status}</span></div>)}
        </div> : <p className={styles.muted}>No task references recorded.</p>}
      </div>}
    </Sheet>
  );
}
