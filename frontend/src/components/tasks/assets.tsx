"use client";

import { useCallback, useState, type ReactNode } from "react";
import { Plus, Search, Trash2 } from "lucide-react";
import { Button, Card, Confirm, Dialog, ErrorText, Input, Pager, Select, Td, Th } from "@/components/ui";
import { taskRequest } from "@/lib/task-client";
import { systemRequest } from "@/lib/system-client";
import type { GraphNode } from "@/lib/task-graph";
import { assetTypes, useAssetInventory, type Asset, type AssetInventory, type AssetType, type ReadAssets } from "@/lib/asset-inventory";
import { cn } from "@/lib/utils";
import { Inspector } from "./inspector";

const readGlobalAssets: ReadAssets = (query, signal) => systemRequest("assets/list?" + query, { signal });

function AssetSearch({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <div className="relative w-full max-w-md">
      <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
      <Input type="search" aria-label="Search assets" className="pl-9" maxLength={200} value={value} placeholder="Search hosts, URLs or asset keys" onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function AssetTable({
  type, inventory, onInspect, action, showCompany = false,
}: {
  type: AssetType | null;
  inventory: AssetInventory;
  onInspect?: (asset: Asset) => void;
  action?: (asset: Asset) => ReactNode;
  showCompany?: boolean;
}) {
  const { data, loading, error, page, size } = inventory;
  const assets = data?.assets ?? [];
  const first = assets.length ? page * size + 1 : 0;
  const details =
    type === "service"
      ? ([["IP", "ip"], ["Port", "port"], ["Status", "status_code"], ["Title", "title"]] as const)
      : type === "root_domain"
        ? ([["ICP registration", "icp"]] as const)
        : ([] as const);
  return (
    <Card className="overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="border-b border-border bg-muted/60">
            <tr>
              {type === "endpoint" && <Th className="pl-4">Method</Th>}
              <Th className={type === "endpoint" ? "" : "pl-4"}>{assetTypes.find((t) => t.key === type)?.heading ?? "Asset"}</Th>
              {!type && <Th>Type</Th>}
              {details.map(([heading]) => (
                <Th key={heading}>{heading}</Th>
              ))}
              <Th>{showCompany ? "Company" : "Source"}</Th>
              {action && <Th className="pr-4 text-right">Actions</Th>}
            </tr>
          </thead>
          <tbody>
            {assets.map((asset) => (
              <tr key={asset.id} className="border-b border-border/70 last:border-0 hover:bg-muted/50">
                {type === "endpoint" && (
                  <Td className="w-16 pl-4">
                    <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{asset.fields?.method ?? "—"}</span>
                  </Td>
                )}
                <Td className={cn("max-w-[44rem] break-all text-xs", type !== "endpoint" && "pl-4")}>
                  {onInspect ? (
                    <button className="text-left font-medium hover:text-brand hover:underline" onClick={() => onInspect(asset)}>
                      {asset.label}
                    </button>
                  ) : (
                    asset.label
                  )}
                </Td>
                {!type && <Td className="text-xs">{assetTypes.find((t) => t.key === asset.type)?.label}</Td>}
                {details.map(([heading, field]) => (
                  <Td key={heading} className="max-w-52 truncate text-xs">
                    {asset.fields?.[field] ?? "—"}
                  </Td>
                ))}
                <Td className="whitespace-nowrap text-xs">
                  {showCompany ? (
                    (asset.company_name ?? "Unassigned")
                  ) : (
                    <span className={cn("rounded-full px-2 py-0.5", asset.manually_linked ? "bg-violet-50 text-violet-700" : "bg-slate-100 text-slate-600")}>
                      {asset.manually_linked ? "Manual link" : "System link"}
                    </span>
                  )}
                </Td>
                {action && <Td className="w-20 pr-4 text-right">{action(asset)}</Td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!assets.length && <p className="p-10 text-center text-sm text-muted-foreground">{error ? "Assets unavailable." : loading ? "Loading assets…" : "No matching assets."}</p>}
      <Pager more={Boolean(data?.next_after_id)} canPrevious={page > 0} loading={loading} onPrevious={inventory.previous} onNext={inventory.next}>
        <div className="flex items-center gap-2">
          <Select
            aria-label="Assets per page"
            className="h-7 text-xs"
            value={String(size)}
            onChange={(e) => inventory.resize(Number(e.target.value))}
            options={[25, 50, 100].map((v) => ({ value: String(v), label: `${v} / page` }))}
          />
          <span className="tabular-nums">{data ? `${first}–${first ? first + assets.length - 1 : 0} / ${data.total}` : "—"}</span>
        </div>
      </Pager>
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
  const read = useCallback<ReadAssets>((q, signal) => taskRequest(`/${id}/assets?${q}`, { signal }), [id]);
  const inventory = useAssetInventory(read, type, query);

  async function change(asset: Asset, action: "add" | "remove") {
    setBusy(true);
    setError(null);
    try {
      await taskRequest(`/${id}/assets${action === "remove" ? `/${asset.id}` : ""}`, {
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
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const total = inventory.counts && Object.values(inventory.counts).reduce((sum, n) => sum + (n ?? 0), 0);

  return (
    <div className="mx-auto max-w-[1400px] space-y-3">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold">Test assets</h2>
          <p className="text-xs text-muted-foreground">{total !== null ? `Total linked to this task: ${total} assets` : "Assets linked to this task"}</p>
        </div>
        <Button
          variant="primary"
          onClick={() => {
            setError(null);
            setAdding(true);
          }}
        >
          <Plus className="h-3.5 w-3.5" /> Add test assets
        </Button>
      </header>
      <ErrorText message={inventory.error} />
      <div className="flex flex-wrap gap-1 rounded-lg border border-border bg-card p-1" role="tablist" aria-label="Test asset categories">
        {assetTypes.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={type === t.key}
            onClick={() => {
              setType(t.key);
              setQuery("");
              inventory.reset();
            }}
            className={cn(
              "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm",
              type === t.key ? "bg-brand-subtle font-medium text-brand" : "text-muted-foreground hover:bg-accent",
            )}
          >
            {t.label}
            <span className="rounded bg-white/70 px-1 text-xs tabular-nums">{inventory.counts ? (inventory.counts[t.key] ?? 0) : "—"}</span>
          </button>
        ))}
      </div>
      <AssetSearch
        value={query}
        onChange={(v) => {
          setQuery(v);
          inventory.reset();
        }}
      />
      <AssetTable
        type={type}
        inventory={inventory}
        onInspect={(asset) => setSelected({ ...asset, kind: "asset", state: "" } as unknown as GraphNode)}
        action={(asset) =>
          asset.manually_linked && (
            <Button
              size="icon"
              variant="ghost"
              aria-label={`Detach ${asset.label}`}
              onClick={() => {
                setError(null);
                setRemoving(asset);
              }}
            >
              <Trash2 className="h-3.5 w-3.5 text-danger" />
            </Button>
          )
        }
      />
      {adding && <AssetPicker busy={busy} error={error} onClose={() => setAdding(false)} onAdd={(asset) => void change(asset, "add")} />}
      <Confirm
        open={Boolean(removing)}
        onOpenChange={(v) => !v && setRemoving(null)}
        title="Detach test asset"
        description={removing?.label ?? ""}
        confirmLabel="Detach"
        pending={busy}
        onConfirm={() => removing && void change(removing, "remove")}
      >
        <ErrorText message={error} />
      </Confirm>
      <Inspector id={id} node={selected} assets onClose={() => setSelected(null)} />
    </div>
  );
}

function AssetPicker({ onClose, onAdd, busy, error }: { onClose: () => void; onAdd: (asset: Asset) => void; busy: boolean; error: string | null }) {
  const [query, setQuery] = useState("");
  const inventory = useAssetInventory(readGlobalAssets, null, query);
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()} size="sheet" title="Add test assets" description="Choose an existing asset from the inventory.">
      <div className="space-y-3">
        <AssetSearch
          value={query}
          onChange={(v) => {
            setQuery(v);
            inventory.reset();
          }}
        />
        <ErrorText message={error ?? inventory.error} />
        <AssetTable
          type={null}
          inventory={inventory}
          showCompany
          action={(asset) => (
            <Button size="xs" disabled={busy} aria-label={`Link ${asset.label}`} onClick={() => onAdd(asset)}>
              Link
            </Button>
          )}
        />
      </div>
    </Dialog>
  );
}
