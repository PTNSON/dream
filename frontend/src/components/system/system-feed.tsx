"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { systemRequest } from "@/lib/system-client";

export type SystemEvent = {
  id: string;
  exploration_id: string | null;
  kind: string;
  data: Record<string, unknown>;
  created_at: string;
};
type EventPage = {
  events: SystemEvent[];
  has_more: boolean;
  has_older?: boolean;
  next_before_id?: string;
  next_after_id: string;
};

export function useSystemEvents(paused: boolean, limit = 100) {
  const [rows, setRows] = useState<SystemEvent[]>([]);
  const [older, setOlder] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const after = useRef<string | null>(null);
  const before = useRef<string | null>(null);
  const active = useRef<AbortController | null>(null);

  const load = useCallback(async (mode: "tail" | "older", showLoading = false) => {
    if (active.current || (mode === "older" && !before.current)) return;
    const request = new AbortController();
    active.current = request;
    if (showLoading) setLoading(true);
    try {
      const initial = after.current === null;
      const query = mode === "older" ? "before_id=" + before.current
        : initial ? "latest=true" : "after_id=" + after.current;
      const result = await systemRequest<EventPage>("events/history?limit=" + limit + "&" + query, { signal: request.signal });
      if (request.signal.aborted) return;
      if (initial || mode === "older") {
        before.current = result.next_before_id ?? null;
        setOlder(result.has_older ?? false);
      }
      if (mode === "tail") {
        after.current = result.next_after_id;
        if (!before.current && result.events.length) before.current = result.events[0].id;
      }
      if (result.events.length) {
        setRows((previous) => {
          const events = mode === "older" ? [...result.events, ...previous] : [...previous, ...result.events];
          return mode === "older" ? events : events.slice(-5000);
        });
      }
      setError(null);
    } catch (error) {
      if (!request.signal.aborted) setError((error as Error).message);
    } finally {
      if (active.current === request) {
        active.current = null;
        setLoading(false);
      }
    }
  }, [limit]);

  useEffect(() => {
    if (paused) return;
    void load("tail");
    const timer = window.setInterval(() => {
      if (!document.hidden) void load("tail");
    }, 2500);
    return () => {
      window.clearInterval(timer);
      if (active.current) {
        active.current.abort();
        active.current = null;
        setLoading(false);
      }
    };
  }, [paused, load]);

  return {
    rows, older, error, loading,
    refresh: () => load("tail", true),
    loadOlder: () => load("older", true),
    clear: () => setRows([]),
  };
}

export function humanizeKind(kind: string) {
  const [table, operation] = kind.split(".");
  const label = table.replaceAll("_", " ");
  const verb = { insert: "created", update: "updated", delete: "deleted" }[operation] ?? operation;
  return verb ? label + " " + verb : label;
}
