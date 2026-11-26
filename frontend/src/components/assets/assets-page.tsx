"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Building2, ChevronLeft, ChevronRight, Download, Globe, LayoutTemplate,
  Link2, Network, Pencil, Plus, RefreshCw, Search, Server, Trash2,
} from "lucide-react";
import { Button, Card, Dialog, Empty, ErrorText, Field, Input, Select } from "@/components/ui";
import { systemRequest } from "@/lib/system-client";
import { dateTime } from "@/lib/task-types";
import { cn } from "@/lib/utils";

const ASSET_TYPES = [
  { key: "root_domain", label: "Root domains", heading: "Domain", Icon: Globe },
  { key: "ip", label: "IPs", heading: "IP address", Icon: Server },
  { key: "subdomain", label: "Subdomains", heading: "Subdomain", Icon: Network },
  { key: "service", label: "Services", heading: "Service", Icon: LayoutTemplate },
  { key: "endpoint", label: "API endpoints", heading: "URL", Icon: Link2 },
] as const;

type AssetType = (typeof ASSET_TYPES)[number]["key"];

type Asset = {
  id: string;
  type: AssetType;
  canonical_key: string;
  label: string;
  created_at: string;
  last_seen: string | null;
  company_id?: string | null;
  company_name?: string | null;
  company_source?: string | null;
  in_scope?: boolean;
  tested?: boolean;
};

type AssetPage = {
  assets: Asset[];
  counts: Partial<Record<AssetType, number>>;
  total: number;
  next_after_id: string | null;
};

type Company = {
  id: string;
  name: string;
  assets_total: number;
  scope: { id: string; kind: string; value: string }[];
};

type AssetDetail = Asset & { payload: Record<string, unknown> | null; parents: number; children: number };
type AssetTaskRef = { id: string; goal: string; status: string };
type CompanyAction = { mode: "add" } | { mode: "edit" | "append" | "delete"; id: string };

export function AssetsPage() {
  const [tab, setTab] = useState<"company" | AssetType>("company");
  const [query, setQuery] = useState("");
  const [cursors, setCursors] = useState<string[]>(["0"]);
  const [assetPage, setAssetPage] = useState<AssetPage | null>(null);
  const [counts, setCounts] = useState<Partial<Record<AssetType, number>>>({});
  const [assetLoading, setAssetLoading] = useState(false);
  const [assetError, setAssetError] = useState<string | null>(null);

  const [companies, setCompanies] = useState<Company[]>([]);
  const [companyLoading, setCompanyLoading] = useState(true);
  const [companyError, setCompanyError] = useState<string | null>(null);

  const [selectedAsset, setSelectedAsset] = useState<Asset | null>(null);
  const [editor, setEditor] = useState<CompanyAction | null>(null);
  const [exporting, setExporting] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);

  const loadCompanies = useCallback(async (signal?: AbortSignal) => {
    setCompanyLoading(true);
    try {
      const rows = await systemRequest<Company[]>("companies", { signal });
      if (!signal?.aborted) {
        setCompanies(rows);
        setCompanyError(null);
      }
    } catch (e) {
      if (!signal?.aborted) setCompanyError(e instanceof Error ? e.message : "Could not load companies.");
    } finally {
      if (!signal?.aborted) setCompanyLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadCompanies(controller.signal);
    return () => controller.abort();
  }, [loadCompanies, reloadTick]);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setAssetLoading(true);
      try {
        const params = new URLSearchParams({
          after_id: cursors[cursors.length - 1],
          limit: "50",
          q: query.trim(),
        });
        if (tab !== "company") params.set("type", tab);
        const data = await systemRequest<AssetPage>(`assets/list?${params.toString()}`, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setAssetPage(data);
          setCounts(data.counts ?? {});
          setAssetError(null);
        }
      } catch (e) {
        if (!controller.signal.aborted) setAssetError(e instanceof Error ? e.message : "Could not load assets.");
      } finally {
        if (!controller.signal.aborted) setAssetLoading(false);
      }
    }, 150);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [tab, query, cursors, reloadTick]);

  const refresh = () => setReloadTick((t) => t + 1);

  async function exportAssets(format: "csv" | "json") {
    if (tab === "company" || exporting) return;
    setExporting(true);
    try {
      const rows: Asset[] = [];
      let cursor: string | null = "0";
      while (cursor !== null) {
        const params: URLSearchParams = new URLSearchParams({ type: tab, q: query.trim(), limit: "500", after_id: cursor });
        const res: AssetPage = await systemRequest<AssetPage>(`assets/list?${params.toString()}`);
        rows.push(...res.assets);
        cursor = res.next_after_id;
      }
      const csvCell = (val: string) => {
        const safe = /^[\s]*[=+@-]|^[\t\r\n]/.test(val) ? `'${val}` : val;
        return `"${safe.replaceAll('"', '""')}"`;
      };
      const csv = [
        "id,type,asset,canonical_key,company,last_seen",
        ...rows.map((a) => [a.id, a.type, a.label, a.canonical_key, a.company_name ?? "", a.last_seen ?? ""].map(csvCell).join(",")),
      ].join("\r\n");
      const blob = new Blob([format === "csv" ? csv : JSON.stringify(rows, null, 2)], {
        type: format === "csv" ? "text/csv;charset=utf-8" : "application/json",
      });
      const href = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = href;
      a.download = `dream-assets-${tab}.${format}`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(href), 1000);
    } finally {
      setExporting(false);
    }
  }

  const totalAssets = Object.values(counts).reduce((sum, c) => sum + (c ?? 0), 0);
  const activeCompany = editor && "id" in editor ? companies.find((c) => c.id === editor.id) : undefined;
  const activeMeta = ASSET_TYPES.find((t) => t.key === tab);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="shrink-0 border-b border-border bg-card px-5 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-auto">
            <h1 className="text-base font-semibold">Assets</h1>
            <p className="text-xs text-muted-foreground">
              Attack Surface Management · Organizations, domains, services & discovered endpoints · Total {totalAssets} assets
            </p>
          </div>
          {tab !== "company" && (
            <>
              <Button size="sm" onClick={() => void exportAssets("csv")} disabled={exporting || assetLoading}>
                <Download className="h-3.5 w-3.5" /> CSV
              </Button>
              <Button size="sm" onClick={() => void exportAssets("json")} disabled={exporting || assetLoading}>
                <Download className="h-3.5 w-3.5" /> JSON
              </Button>
            </>
          )}
          <Button size="sm" onClick={refresh} disabled={assetLoading || companyLoading}>
            <RefreshCw className={cn("h-3.5 w-3.5", (assetLoading || companyLoading) && "animate-spin")} /> Refresh
          </Button>
          <Button size="sm" variant="primary" onClick={() => setEditor({ mode: "add" })}>
            <Building2 className="h-3.5 w-3.5" /> Add company
          </Button>
        </div>

        <nav className="-mb-3 mt-2.5 flex gap-1 overflow-x-auto" role="tablist" aria-label="Asset categories">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "company"}
            onClick={() => setTab("company")}
            className={cn(
              "inline-flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-sm transition-colors",
              tab === "company" ? "border-brand font-medium text-brand" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            <Building2 className="h-3.5 w-3.5" />
            Companies
            <span className="rounded-full bg-muted px-1.5 py-0.2 text-[11px] text-muted-foreground">{companies.length}</span>
          </button>

          {ASSET_TYPES.map(({ key, label, Icon }) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              onClick={() => {
                setTab(key);
                setCursors(["0"]);
              }}
              className={cn(
                "inline-flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-sm transition-colors",
                tab === key ? "border-brand font-medium text-brand" : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
              <span className="rounded-full bg-muted px-1.5 py-0.2 text-[11px] text-muted-foreground">{counts[key] ?? 0}</span>
            </button>
          ))}
        </nav>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <ErrorText message={companyError ?? assetError} />

        {tab === "company" ? (
          <div className="mx-auto max-w-5xl space-y-3">
            {companies.length > 0 ? (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {companies.map((c) => (
                  <Card key={c.id} className="p-4">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-semibold">{c.name}</h3>
                        <p className="text-xs text-muted-foreground">{c.assets_total} linked assets · {c.scope.length} scope rules</p>
                      </div>
                      <div className="flex items-center gap-1">
                        <Button size="xs" onClick={() => setEditor({ mode: "append", id: c.id })}>
                          <Plus className="h-3 w-3" /> Scope
                        </Button>
                        <Button size="icon" onClick={() => setEditor({ mode: "edit", id: c.id })} aria-label={`Edit ${c.name}`}>
                          <Pencil className="h-3.5 w-3.5" />
                        </Button>
                        <Button size="icon" variant="danger-outline" onClick={() => setEditor({ mode: "delete", id: c.id })} aria-label={`Delete ${c.name}`}>
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>

                    {c.scope.length > 0 ? (
                      <div className="mt-3 flex flex-wrap gap-1.5">
                        {c.scope.map((s) => (
                          <span key={s.id} className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/40 px-2 py-0.5 text-xs">
                            <span className="text-[10px] uppercase text-muted-foreground">{s.kind.replaceAll("_", " ")}:</span>
                            <span className="font-mono">{s.value}</span>
                          </span>
                        ))}
                      </div>
                    ) : (
                      <p className="mt-3 text-xs text-muted-foreground">No scope rules yet. Add a root domain, subdomain, IP, or CIDR.</p>
                    )}
                  </Card>
                ))}
              </div>
            ) : (
              <Empty title={companyLoading ? "Loading companies…" : "No companies yet"}>
                Create a company and attach domains/IPs to scope new tasks cleanly.
              </Empty>
            )}
          </div>
        ) : (
          <div className="mx-auto max-w-6xl space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative flex-1 min-w-[240px]">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
                <Input
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    setCursors(["0"]);
                  }}
                  placeholder={`Search ${activeMeta?.label.toLowerCase() ?? "assets"}…`}
                  className="pl-9"
                />
              </div>
            </div>

            <Card className="overflow-hidden">
              {assetPage && assetPage.assets.length > 0 ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
                      <tr>
                        <th className="px-4 py-2.5 font-medium">{activeMeta?.heading ?? "Asset"}</th>
                        <th className="px-4 py-2.5 font-medium">Canonical key</th>
                        <th className="px-4 py-2.5 font-medium">Company</th>
                        <th className="px-4 py-2.5 font-medium">Last seen</th>
                        <th className="px-4 py-2.5 font-medium text-right">ID</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {assetPage.assets.map((asset) => (
                        <tr
                          key={asset.id}
                          onClick={() => setSelectedAsset(asset)}
                          className="cursor-pointer transition-colors hover:bg-muted/40"
                        >
                          <td className="max-w-xs truncate px-4 py-2.5 font-medium">{asset.label}</td>
                          <td className="max-w-xs truncate px-4 py-2.5 font-mono text-xs text-muted-foreground">{asset.canonical_key}</td>
                          <td className="px-4 py-2.5 text-xs">{asset.company_name ?? <span className="text-muted-foreground">—</span>}</td>
                          <td className="px-4 py-2.5 text-xs text-muted-foreground">{dateTime(asset.last_seen)}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-xs text-muted-foreground">#{asset.id}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <Empty title={assetLoading ? "Loading assets…" : "No assets found"}>
                  Discovered domains, IPs, services, and endpoints across tasks will appear here.
                </Empty>
              )}
            </Card>

            <div className="flex items-center justify-end gap-2">
              <Button
                size="sm"
                disabled={cursors.length <= 1 || assetLoading}
                onClick={() => setCursors((c) => c.slice(0, -1))}
              >
                <ChevronLeft className="h-3.5 w-3.5" /> Previous
              </Button>
              <Button
                size="sm"
                disabled={!assetPage?.next_after_id || assetLoading}
                onClick={() => assetPage?.next_after_id && setCursors((c) => [...c, assetPage.next_after_id!])}
              >
                Next <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        )}
      </div>

      {editor && (editor.mode === "add" || activeCompany) && (
        <CompanyDialog action={editor} company={activeCompany} onClose={() => setEditor(null)} onChanged={refresh} />
      )}

      {selectedAsset && (
        <AssetDetailDialog
          asset={selectedAsset}
          companies={companies}
          onClose={() => setSelectedAsset(null)}
          onChanged={refresh}
        />
      )}
    </div>
  );
}

function CompanyDialog({
  action, company, onClose, onChanged,
}: {
  action: CompanyAction;
  company?: Company;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [name, setName] = useState(company?.name ?? "");
  const [scope, setScope] = useState(company?.scope ?? []);
  const [kind, setKind] = useState("root_domain");
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const path = company ? `companies/${company.id}` : "companies";

  async function mutate(target: string, method: "POST" | "PUT" | "DELETE", body?: unknown, done = onClose) {
    setBusy(true);
    setError(null);
    try {
      await systemRequest(target, { method, body: body === undefined ? undefined : JSON.stringify(body) });
      onChanged();
      done();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Operation failed.");
    } finally {
      setBusy(false);
    }
  }

  const title =
    action.mode === "add"
      ? "Add company"
      : action.mode === "edit"
        ? "Edit company"
        : action.mode === "append"
          ? "Add scope rule"
          : "Delete company";

  return (
    <Dialog open onOpenChange={(v) => !v && onClose()} title={title} description={company?.name ?? "Organize assets under a target organization."}>
      <div className="space-y-4">
        <ErrorText message={error} />

        {(action.mode === "add" || action.mode === "edit") && (
          <form
            className="space-y-3"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              if (name.trim()) void mutate(path, action.mode === "add" ? "POST" : "PUT", { name: name.trim() });
            }}
          >
            <Field label="Company name">
              <Input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} placeholder="e.g. Juice Shop Lab" required disabled={busy} />
            </Field>
            <div className="flex justify-end gap-2">
              <Button onClick={onClose} disabled={busy}>Cancel</Button>
              <Button type="submit" variant="primary" loading={busy} disabled={!name.trim()}>Save</Button>
            </div>
          </form>
        )}

        {action.mode === "edit" && scope.length > 0 && (
          <div className="space-y-2 border-t border-border pt-3">
            <h4 className="text-xs font-semibold uppercase text-muted-foreground">Scope rules</h4>
            {scope.map((rule) => (
              <div key={rule.id} className="flex items-center justify-between gap-2 rounded-md border border-border px-3 py-1.5 text-sm">
                <span className="truncate font-mono">{rule.value}</span>
                <Button
                  size="icon"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => void mutate(`${path}/scope/${rule.id}`, "DELETE", undefined, () => setScope((r) => r.filter((x) => x.id !== rule.id)))}
                  aria-label={`Remove ${rule.value}`}
                >
                  <Trash2 className="h-3.5 w-3.5 text-danger" />
                </Button>
              </div>
            ))}
          </div>
        )}

        {action.mode === "append" && (
          <form
            className="space-y-3"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              if (value.trim()) void mutate(`${path}/scope`, "POST", { kind, value: value.trim() });
            }}
          >
            <Field label="Scope type">
              <Select
                value={kind}
                onChange={(e) => setKind(e.target.value)}
                options={[
                  { value: "root_domain", label: "Root domain" },
                  { value: "subdomain", label: "Subdomain" },
                  { value: "ip", label: "IP" },
                  { value: "cidr", label: "CIDR" },
                ]}
              />
            </Field>
            <Field label="Scope value">
              <Input value={value} maxLength={2000} onChange={(e) => setValue(e.target.value)} placeholder="example.com or 192.0.2.0/24" required disabled={busy} />
            </Field>
            <div className="flex justify-end gap-2">
              <Button onClick={onClose} disabled={busy}>Cancel</Button>
              <Button type="submit" variant="primary" loading={busy} disabled={!value.trim()}>Add scope</Button>
            </div>
          </form>
        )}

        {action.mode === "delete" && (
          <div className="space-y-3">
            <p className="text-sm text-muted-foreground">Are you sure you want to remove <strong>{company?.name}</strong> from Assets?</p>
            <div className="flex justify-end gap-2">
              <Button onClick={onClose} disabled={busy}>Cancel</Button>
              <Button variant="danger" loading={busy} onClick={() => void mutate(path, "DELETE")}>Delete company</Button>
            </div>
          </div>
        )}
      </div>
    </Dialog>
  );
}

function AssetDetailDialog({
  asset, companies, onClose, onChanged,
}: {
  asset: Asset;
  companies: Company[];
  onClose: () => void;
  onChanged: () => void;
}) {
  const [detail, setDetail] = useState<AssetDetail | null>(null);
  const [children, setChildren] = useState<Asset[]>([]);
  const [tasks, setTasks] = useState<AssetTaskRef[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const opts = { signal: controller.signal };
    void Promise.all([
      systemRequest<AssetDetail>(`assets/${asset.id}`, opts),
      systemRequest<{ nodes: Asset[] }>(`assets/${asset.id}/neighbors?direction=children`, opts),
      systemRequest<{ tasks: AssetTaskRef[] }>(`assets/${asset.id}/tasks`, opts),
    ])
      .then(([d, c, t]) => {
        if (controller.signal.aborted) return;
        setDetail(d);
        setChildren(c.nodes ?? []);
        setTasks(t.tasks ?? []);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load asset details.");
      });
    return () => controller.abort();
  }, [asset.id]);

  async function assignCompany(companyId: string) {
    setSaving(true);
    setError(null);
    try {
      await systemRequest(`assets/${asset.id}/company`, {
        method: "PUT",
        body: JSON.stringify({ company_id: companyId === "none" ? null : companyId }),
      });
      setDetail(await systemRequest<AssetDetail>(`assets/${asset.id}`));
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update company.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open onOpenChange={(v) => !v && onClose()} size="sheet" title={asset.label} description={`${asset.type.replaceAll("_", " ")} · #${asset.id}`}>
      <div className="space-y-4">
        <ErrorText message={error} />
        {!detail && !error && <p className="text-sm text-muted-foreground">Loading asset details…</p>}
        {detail && (
          <>
            <div className="flex flex-wrap gap-3 text-xs text-muted-foreground">
              <span>Created {dateTime(detail.created_at)}</span>
              <span>Last seen {dateTime(detail.last_seen)}</span>
              <span>{detail.parents} parents · {detail.children} children</span>
            </div>

            <Field label="Canonical key">
              <pre className="overflow-x-auto rounded-md border border-border bg-muted/40 p-2.5 font-mono text-xs">{detail.canonical_key}</pre>
            </Field>

            <Field label="Assigned company">
              <Select
                value={String(detail.company_id ?? "none")}
                onChange={(e) => void assignCompany(e.target.value)}
                disabled={saving}
                options={[
                  { value: "none", label: "Unassigned" },
                  ...companies.map((c) => ({ value: c.id, label: c.name })),
                ]}
              />
            </Field>

            <div>
              <h4 className="mb-1.5 text-xs font-semibold uppercase text-muted-foreground">Children ({children.length})</h4>
              {children.length ? (
                <div className="space-y-1">
                  {children.map((c) => (
                    <div key={c.id} className="flex items-center justify-between rounded-md border border-border px-3 py-1.5 text-xs">
                      <span className="truncate font-mono">{c.label}</span>
                      <span className="text-muted-foreground">{c.type.replaceAll("_", " ")}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">No child assets recorded.</p>
              )}
            </div>

            <div>
              <h4 className="mb-1.5 text-xs font-semibold uppercase text-muted-foreground">Linked Tasks ({tasks.length})</h4>
              {tasks.length ? (
                <div className="space-y-1">
                  {tasks.map((t) => (
                    <div key={t.id} className="flex items-center justify-between rounded-md border border-border px-3 py-1.5 text-xs">
                      <span className="truncate font-medium">#{t.id} {t.goal}</span>
                      <span className="text-muted-foreground">{t.status}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">No linked tasks.</p>
              )}
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}
