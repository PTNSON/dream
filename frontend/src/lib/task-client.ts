"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { PageData } from "./task-types";

export async function taskRequest<T>(
  path: string,
  options?: RequestInit,
): Promise<T> {
  const response = await fetch(`/api/tasks${path}`, {
    cache: "no-store",
    ...options,
    headers: {
      ...(options?.body ? { "Content-Type": "application/json" } : {}),
      ...options?.headers,
    },
  });
  const json = response.headers
    .get("content-type")
    ?.includes("application/json")
    ? await response.json()
    : await response.text();
  if (!response.ok)
    throw new Error(json.detail || "Could not complete the task request.");
  return json as T;
}

export function useTaskResource<T>(path: string | null, interval = 5000) {
  const [snapshot, setSnapshot] = useState<{ path: string; data: T } | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((value) => value + 1), []);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let busy = false;
    setError(null);
    const load = async () => {
      if (busy || controller.signal.aborted) return;
      busy = true;
      setLoading(true);
      try {
        const data = await taskRequest<T>(path, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setSnapshot({ path, data });
          setError(null);
        }
      } catch (e) {
        if (!controller.signal.aborted)
          setError(
            e instanceof Error ? e.message : "Could not load task data.",
          );
      } finally {
        busy = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    void load();
    const timer = interval
      ? window.setInterval(() => {
          if (!document.hidden) void load();
        }, interval)
      : null;
    return () => {
      controller.abort();
      if (timer) clearInterval(timer);
    };
  }, [path, version, interval]);
  return {
    data: snapshot?.path === path ? snapshot.data : null,
    error,
    loading,
    reload,
  };
}

export function useTaskPages<T extends { id: string | number }>(
  path: string | null,
  key: string,
  interval = 5000,
) {
  const [store, setStore] = useState<{
    path: string;
    rows: T[];
    cursor: string;
    more: boolean;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [version, setVersion] = useState(0);
  const cursorRef = useRef("0");
  const busyRef = useRef(false);
  const reload = useCallback(() => setVersion((value) => value + 1), []);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    cursorRef.current = "0";
    busyRef.current = false;
    setStore(null);
    setError(null);
    async function load() {
      if (busyRef.current || controller.signal.aborted) return;
      busyRef.current = true;
      setLoading(true);
      try {
        const result = await taskRequest<PageData>(
          `${path}${path!.includes("?") ? "&" : "?"}after_id=${cursorRef.current}`,
          { signal: controller.signal },
        );
        if (controller.signal.aborted) return;
        const incoming = (result[key] ?? []) as T[];
        const next =
          result.next_after_id ??
          (incoming.length
            ? String(incoming[incoming.length - 1].id)
            : cursorRef.current);
        setStore((previous) => {
          const map = new Map(
            (previous?.path === path ? previous.rows : []).map((row) => [
              String(row.id),
              row,
            ]),
          );
          incoming.forEach((row) => map.set(String(row.id), row));
          return {
            path: path!,
            rows: Array.from(map.values()),
            cursor: next,
            more: result.has_more,
          };
        });
        // Continue from the last committed ID, including when the first page was empty.
        cursorRef.current = next;
        setError(null);
      } catch (e) {
        if (!controller.signal.aborted)
          setError(
            e instanceof Error ? e.message : "Could not load task history.",
          );
      } finally {
        if (!controller.signal.aborted) {
          busyRef.current = false;
          setLoading(false);
        }
      }
    }
    void load();
    const timer = interval
      ? window.setInterval(() => {
          if (!document.hidden) void load();
        }, interval)
      : null;
    const listener = () => void load();
    window.addEventListener(`task-page:${path}`, listener);
    return () => {
      controller.abort();
      if (timer) clearInterval(timer);
      window.removeEventListener(`task-page:${path}`, listener);
    };
  }, [path, key, interval, version]);
  const loadMore = useCallback(() => {
    if (path) window.dispatchEvent(new Event(`task-page:${path}`));
  }, [path]);
  return {
    rows: store?.path === path ? store.rows : [],
    more: store?.path === path ? store.more : false,
    error,
    loading,
    reload,
    loadMore,
  };
}
