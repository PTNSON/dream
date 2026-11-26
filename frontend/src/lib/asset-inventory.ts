"use client";

import { useEffect, useState } from "react";

export const assetTypes = [
  { key: "root_domain", label: "Root domain", heading: "Domain" },
  { key: "ip", label: "IP", heading: "IP address" },
  { key: "subdomain", label: "Subdomain", heading: "Subdomain" },
  { key: "service", label: "Service", heading: "Service" },
  { key: "endpoint", label: "API endpoint", heading: "URL" },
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
  manually_linked?: boolean;
  in_scope?: boolean;
  tested?: boolean;
  fields?: Partial<Record<"method" | "port" | "status_code" | "title" | "ip" | "icp" | "protocol", string | number>>;
};
export type AssetPage = { assets: Asset[]; counts: Partial<Record<AssetType, number>>; total: number; next_after_id: string | null };
export type ReadAssets = (query: string, signal?: AbortSignal) => Promise<AssetPage>;

/** Cursor-paged asset list (task-linked or global inventory), filtered by type and search. */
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
    const timer = window.setTimeout(
      async () => {
        try {
          const data = await read(request, controller.signal);
          if (controller.signal.aborted) return;
          setCounts(data.counts);
          if (!data.assets.length && cursors.length > 1) {
            setCursors(["0"]);
            return;
          }
          setSnapshot({ key: request, data });
        } catch (e) {
          if (!controller.signal.aborted) setError((e as Error).message);
        } finally {
          if (!controller.signal.aborted) setLoading(false);
        }
      },
      query.trim() ? 200 : 0,
    );
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [read, request, version, query, cursors.length]);
  const data = snapshot?.key === request ? snapshot.data : null;
  return {
    data,
    counts,
    error,
    loading,
    size,
    page: cursors.length - 1,
    reset: () => setCursors(["0"]),
    reload: () => setVersion((v) => v + 1),
    previous: () => setCursors((v) => v.slice(0, -1)),
    next: () => data?.next_after_id && setCursors((v) => [...v, data.next_after_id!]),
    resize: (value: number) => {
      setSize(value);
      setCursors(["0"]);
    },
  };
}
export type AssetInventory = ReturnType<typeof useAssetInventory>;
