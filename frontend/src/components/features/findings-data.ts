"use client";

import { useEffect, useState } from "react";
import { systemRequest } from "@/lib/system-client";

export const severities = ["critical", "high", "medium", "low", "info", "unrated"] as const;
export type FindingSeverity = (typeof severities)[number];
export type FindingState = "confirmed" | "dismissed";

export type FindingAsset = { id: string; type: string; label: string };
export type FindingRow = {
  id: string;
  task_id: string;
  task_goal: string;
  title: string;
  summary: string;
  severity: FindingSeverity;
  state: FindingState;
  category: string;
  assets: FindingAsset[];
  created_at: string;
  updated_at: string;
};
export type FindingGroup = { id: string; goal: string; count: number; critical: number; high: number };
export type FindingPage<T> = { items: T[]; page: number; total: number; has_more: boolean };
export type FindingMeta = {
  total: number;
  severity: Record<FindingSeverity, number>;
  state: Record<FindingState, number>;
  categories: string[];
  tasks: Pick<FindingGroup, "id" | "goal" | "count">[];
};
export type AssetNode = FindingAsset & { parent_id: string | null; count: number };
export type FindingAssetTree = { total: number; unlinked: number; items: AssetNode[]; truncated: boolean };

export function findingsPath(path: string, query: string, extra: Record<string, string | number> = {}) {
  const params = new URLSearchParams(query);
  for (const [key, value] of Object.entries(extra)) params.set(key, String(value));
  const search = params.toString();
  return path + (search ? "?" + search : "");
}

export function useFindingRead<T>(path: string, revision = 0) {
  const [state, setState] = useState<{ path: string; data: T | null; error: string | null } | null>(null);
  const [pending, setPending] = useState(true);
  useEffect(() => {
    const request = new AbortController();
    setPending(true);
    systemRequest<T>(path, { signal: request.signal }).then((data) => {
      if (!request.signal.aborted) setState({ path, data, error: null });
    }).catch((error: Error) => {
      if (!request.signal.aborted) setState({ path, data: null, error: error.message });
    }).finally(() => {
      if (!request.signal.aborted) setPending(false);
    });
    return () => request.abort();
  }, [path, revision]);
  return {
    data: state?.path === path ? state.data : null,
    error: state?.path === path ? state.error : null,
    loading: pending || state?.path !== path,
  };
}
