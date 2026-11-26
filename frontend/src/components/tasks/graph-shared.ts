"use client";

import { useEffect, useState } from "react";
import { taskRequest } from "@/lib/task-client";
import { readTaskGraph, type GraphData, type GraphPage } from "@/lib/task-graph";

export const nodeColors: Record<string, string> = {
  begin: "#64748b",
  goal: "#059669",
  intent: "#2563eb",
  fact: "#d97706",
  finding: "#dc2626",
  hint: "#7c3aed",
  digest: "#0d9488",
  root_domain: "#7c3aed",
  subdomain: "#2563eb",
  ip: "#0e7490",
  service: "#b45309",
  endpoint: "#dc2626",
  company: "#475569",
  scope_root: "#334155",
};

export const kindLabel = (kind: string) => (kind === "begin" ? "Start" : kind[0].toUpperCase() + kind.slice(1));

/** Exploration graph (`assets=false`) or task asset graph; refreshes every 15s. */
export function useTaskGraph(id: string, assets = false) {
  const [data, setData] = useState<GraphData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [version, setVersion] = useState(0);
  const [pages, setPages] = useState(4);
  useEffect(() => {
    const controller = new AbortController();
    let busy = false;
    const load = async () => {
      if (busy || controller.signal.aborted) return;
      busy = true;
      setLoading(true);
      try {
        const next = await readTaskGraph(
          (query) => taskRequest<GraphPage>(`/${id}/${assets ? "asset-graph" : "graph"}?${query}`, { signal: controller.signal }),
          pages,
        );
        if (!controller.signal.aborted) {
          setData(next);
          setError(null);
        }
      } catch (e) {
        if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load graph.");
      } finally {
        busy = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    void load();
    const timer = setInterval(() => !document.hidden && void load(), 15000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [id, assets, version, pages]);
  return { data, error, loading, reload: () => setVersion((v) => v + 1), loadMore: () => setPages((v) => v + 4) };
}
