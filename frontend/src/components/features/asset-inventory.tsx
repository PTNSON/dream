"use client";

import { useEffect, useState, type ReactNode } from "react";
import { Building2, ChevronLeft, ChevronRight, Globe, LayoutTemplate, Link2, Network, Search } from "lucide-react";
import { Button } from "../ui/button";
import { Card } from "../ui/card";
import { Input } from "../ui/input";
import { TabsTrigger } from "../ui/tabs";

export const assetTypes = [
  { key: "root_domain", label: "Root domain", heading: "Domain", icon: Globe },
  { key: "ip", label: "IP", heading: "IP address", icon: Network },
  { key: "subdomain", label: "Subdomain", heading: "Subdomain", icon: Globe },
  { key: "service", label: "Service", heading: "Service", icon: LayoutTemplate },
  { key: "endpoint", label: "API endpoint", heading: "URL", icon: Link2 },
] as const;
export type AssetType = (typeof assetTypes)[number]["key"];
export type Asset = {
  id: string;
  type: AssetType;
  canonical_key: string;
  label: string;
  created_at: string;
  last_seen: string | null;
  company_id?: string | null;
  company_name?: string | null;
  company_source?: string | null;
  manually_linked?: boolean;
  in_scope?: boolean;
  tested?: boolean;
  fields?: Partial<Record<"method" | "port" | "status_code" | "title" | "ip" | "icp" | "protocol", string | number>>;
};
export type AssetPage = {
  assets: Asset[];
  counts: Partial<Record<AssetType, number>>;
  total: number;
  next_after_id: string | null;
};
export type ReadAssets = (query: string, signal?: AbortSignal) => Promise<AssetPage>;

export function useAssetInventory(read: ReadAssets, type: AssetType | null, query: string) {
  const [size, setSize] = useState(50);
  const [cursors, setCursors] = useState(["0"]);
  const [snapshot, setSnapshot] = useState<{ key: string; data: AssetPage } | null>(null);
  const [counts, setCounts] = useState<AssetPage["counts"] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [version, setVersion] = useState(0);
  const key = new URLSearchParams({ after_id: cursors.at(-1)!, limit: String(size), q: query.trim() });
  if (type) key.set("type", type);
  const request = key.toString();
  useEffect(() => {
    const controller = new AbortController();
    setError(null);
    setLoading(true);
    const timer = window.setTimeout(async () => {
      try {
        const data = await read(request, controller.signal);
        if (controller.signal.aborted) return;
        setCounts(data.counts);
        if (!data.assets.length && cursors.length > 1) {
          setCursors(["0"]);
          return;
        }
        setSnapshot({ key: request, data });
      } catch (cause) {
        if (!controller.signal.aborted) setError((cause as Error).message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, query.trim() ? 200 : 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [read, request, version, query, cursors.length]);
  const data = snapshot?.key === request ? snapshot.data : null;
  return {
    data, counts, error, loading, size, page: cursors.length - 1,
    reset: () => setCursors(["0"]),
    reload: () => setVersion((value) => value + 1),
    previous: () => setCursors((value) => value.slice(0, -1)),
    next: () => {
      if (data?.next_after_id) setCursors((value) => [...value, data.next_after_id!]);
    },
    resize: (value: number) => { setSize(value); setCursors(["0"]); },
  };
}

export function AssetTypeTabs({ counts, companyCount }: {
  counts: AssetPage["counts"] | null;
  companyCount?: number;
}) {
  return <>
    {companyCount !== undefined && (
      <TabsTrigger value="company">
        <Building2 className="size-3.5" aria-hidden="true" /> Companies
        <span className="tabular-nums text-muted-foreground">{companyCount}</span>
      </TabsTrigger>
    )}
    {assetTypes.map(({ key, label, icon: Icon }) => (
      <TabsTrigger key={key} value={key}>
        <Icon className="size-3.5" aria-hidden="true" /> {label}
        <span className="tabular-nums text-muted-foreground">{counts ? counts[key] ?? 0 : "—"}</span>
      </TabsTrigger>
    ))}
  </>;
}

export const tableCell = "px-2 py-2 align-middle";
export const inventoryChip = "inline-flex rounded-full bg-muted px-2 py-0.5 text-xs";

export function AssetSearch({ label, value, onChange }: {
  label: string; value: string; onChange: (value: string) => void;
}) {
  return (
    <div className="relative w-full max-w-lg">
      <Search aria-hidden="true" className="pointer-events-none absolute left-2.5 top-2 size-4 text-muted-foreground" />
      <Input type="search" aria-label={label} className="pl-8" maxLength={200} value={value}
        placeholder="Search hosts, URLs or asset keys" onChange={(event) => onChange(event.target.value)} />
    </div>
  );
}

export function InventoryTable({ label, headings, columnClasses, empty, children, footer, className = "" }: {
  label: string;
  headings: string[];
  columnClasses?: string[];
  empty?: string;
  children?: ReactNode;
  footer?: ReactNode;
  className?: string;
}) {
  return (
    <Card className={`flex min-h-0 flex-col overflow-hidden shadow-none ${className}`}>
      <div className="min-h-0 flex-1 overflow-auto">
        <table aria-label={label} className={`w-full text-left text-sm ${columnClasses ? "min-w-[34rem] table-fixed" : ""}`}>
          {columnClasses && (
            <colgroup>
              {headings.map((heading, index) => <col key={heading} className={columnClasses[index]} />)}
            </colgroup>
          )}
          <thead className="sticky top-0 z-[1] bg-card">
            <tr className="border-b">
              {headings.map((heading) => (
                <th key={heading} scope="col" className={`h-10 whitespace-nowrap px-2 font-medium ${["Actions", "Asset count"].includes(heading) ? "text-right" : ""}`}>
                  {heading}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="[&_tr:last-child]:border-0">
            {children}
            {empty && <tr><td colSpan={headings.length} className="p-10 text-center text-sm text-muted-foreground">{empty}</td></tr>}
          </tbody>
        </table>
      </div>
      {footer}
    </Card>
  );
}

export function AssetTable({ label, type, inventory, onInspect, action, showCompany = false, className }: {
  label: string;
  type: AssetType | null;
  inventory: ReturnType<typeof useAssetInventory>;
  onInspect?: (asset: Asset) => void;
  action?: (asset: Asset) => ReactNode;
  showCompany?: boolean;
  className?: string;
}) {
  const { data, loading, error, page, size } = inventory;
  const assets = data?.assets ?? [];
  const first = assets.length ? page * size + 1 : 0;
  const detailColumns = type === "service" ? [["IP", "ip"], ["Port", "port"], ["Status", "status_code"], ["Title", "title"]] as const
    : type === "root_domain" ? [["ICP registration", "icp"]] as const : [];
  const headings = [...(type === "endpoint" ? ["Method"] : []), assetTypes.find(({ key }) => key === type)?.heading ?? "Asset",
    ...(!type ? ["Type"] : []), ...detailColumns.map(([heading]) => heading), showCompany ? "Company" : "Source",
    ...(action ? ["Actions"] : [])];
  return (
    <InventoryTable
      label={label}
      className={className}
      headings={headings}
      empty={assets.length ? undefined : error ? "Assets unavailable." : loading ? "Loading assets…" : "No matching assets."}
      footer={
        <div className="flex min-h-10 flex-wrap items-center gap-2 border-t bg-muted/40 px-3 py-1.5 text-xs text-muted-foreground">
          <select aria-label="Assets per page" className="h-7 rounded-lg border bg-background px-2" value={size} onChange={(event) => inventory.resize(Number(event.target.value))}>
            {[25, 50, 100].map((value) => <option key={value} value={value}>{value} / page</option>)}
          </select>
          <span className="tabular-nums" aria-live="polite">{data ? `${first}–${first ? first + assets.length - 1 : 0} / ${data.total}` : "—"}</span>
          {(page > 0 || data?.next_after_id) && <div className="ml-auto flex gap-1">
            <Button size="icon-sm" variant="outline" aria-label="Previous page" onClick={inventory.previous} disabled={!page || loading}><ChevronLeft /></Button>
            <Button size="icon-sm" variant="outline" aria-label="Next page" onClick={inventory.next} disabled={!data?.next_after_id || loading}><ChevronRight /></Button>
          </div>}
        </div>
      }
    >
      {assets.map((asset) => (
        <tr key={asset.id} className="border-b transition-colors hover:bg-muted/50">
          {type === "endpoint" && <td className={tableCell + " w-16"}><span className={inventoryChip + " font-mono"}>{asset.fields?.method ?? "—"}</span></td>}
          <td className={`${tableCell} max-w-[min(52vw,44rem)] break-all text-xs`}>
            {onInspect ? <button type="button" className="text-left font-medium hover:underline" onClick={() => onInspect(asset)}>{asset.label}</button> : asset.label}
          </td>
          {!type && <td className={tableCell}>{assetTypes.find(({ key }) => key === asset.type)?.label}</td>}
          {detailColumns.map(([heading, field]) => (
            <td key={heading} className={`${tableCell} max-w-52 truncate text-xs`} title={String(asset.fields?.[field] ?? "")}>{asset.fields?.[field] ?? "—"}</td>
          ))}
          <td className={`${tableCell} w-1/5 whitespace-nowrap text-xs`}>
            {showCompany ? asset.company_name ?? "Unassigned" : <span className="inline-flex rounded-full border px-2 py-0.5">{asset.manually_linked ? "Manual link" : "System link"}</span>}
          </td>
          {action && <td className={`${tableCell} w-16 text-right`}>{action(asset)}</td>}
        </tr>
      ))}
    </InventoryTable>
  );
}
