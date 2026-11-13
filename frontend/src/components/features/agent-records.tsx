"use client";

import { useTaskPages } from "@/lib/task-client";
import type { AgentEvent, Session } from "@/lib/task-types";

export function useTaskSessions(taskId: string | null, interval = 5000) {
  return useTaskPages<Session>(
    taskId ? `/${taskId}/sessions?limit=100` : null,
    "sessions",
    interval,
  );
}

export function useSessionEvents(
  taskId: string | null,
  sessionId: string | null,
  interval = 5000,
) {
  return useTaskPages<AgentEvent>(
    taskId && sessionId
      ? `/${taskId}/sessions/${sessionId}/events?limit=100`
      : null,
    "events",
    interval,
  );
}

export type ToolRun = {
  id: string;
  tool: string;
  status: "ok" | "error" | "running";
  start: AgentEvent;
  end: AgentEvent | null;
  started_at: string;
  ended_at: string | null;
};

export function pairToolRuns(events: AgentEvent[]): ToolRun[] {
  const starts = new Map<string, AgentEvent>();
  const ends = new Map<string, AgentEvent>();
  for (const event of events) {
    if (!event.kind.startsWith("tool_")) continue;
    if (event.kind === "tool_start") starts.set(event.run_id ?? event.id, event);
    else ends.set(event.run_id ?? event.id, event);
  }
  const rows: ToolRun[] = [];
  for (const [key, start] of starts) {
    const end = ends.get(key) ?? null;
    rows.push({
      id: start.id,
      tool: start.tool_name ?? start.name ?? "Tool",
      status: end
        ? end.kind === "tool_error"
          ? "error"
          : "ok"
        : "running",
      start,
      end,
      started_at: start.created_at,
      ended_at: end?.created_at ?? null,
    });
  }
  for (const [key, end] of ends) {
    if (!starts.has(key))
      rows.push({
        id: end.id,
        tool: end.tool_name ?? end.name ?? "Tool",
        status: end.kind === "tool_error" ? "error" : "ok",
        start: end,
        end,
        started_at: end.created_at,
        ended_at: end.created_at,
      });
  }
  return rows.sort((a, b) =>
    BigInt(a.start.id) < BigInt(b.start.id) ? -1 : 1,
  );
}

export type LlmRecord = {
  id: string;
  kind: string;
  model: string | null;
  inputTokens: number | null;
  outputTokens: number | null;
  cacheRead: number | null;
  event: AgentEvent;
  created_at: string;
};

function numberOrNone(value: unknown) {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? value
    : null;
}

export function toLlmRecord(event: AgentEvent): LlmRecord {
  const generations = event.data.generations;
  let model: string | null = null;
  let inputTokens: number | null = null;
  let outputTokens: number | null = null;
  let cacheRead: number | null = null;
  const group = Array.isArray(generations) ? generations[0] : null;
  const first = Array.isArray(group) ? group[0] : group;
  if (first && typeof first === "object") {
    const item = first as Record<string, unknown>;
    const body =
      item.data && typeof item.data === "object"
        ? (item.data as Record<string, unknown>)
        : item;
    const meta =
      body.response_metadata && typeof body.response_metadata === "object"
        ? (body.response_metadata as Record<string, unknown>)
        : {};
    model =
      (typeof meta.model_name === "string" && meta.model_name) ||
      (typeof meta.model === "string" && meta.model) ||
      null;
    const rawFallback = meta.token_usage ?? meta.usage;
    const fallback: Record<string, unknown> =
      rawFallback && typeof rawFallback === "object"
        ? (rawFallback as Record<string, unknown>)
        : {};
    const usage: Record<string, unknown> =
      body.usage_metadata && typeof body.usage_metadata === "object"
        ? (body.usage_metadata as Record<string, unknown>)
        : typeof fallback === "object"
          ? fallback
          : {};
    inputTokens = numberOrNone(usage.input_tokens ?? usage.prompt_tokens);
    outputTokens = numberOrNone(usage.output_tokens ?? usage.completion_tokens);
    cacheRead = numberOrNone(
      usage.cache_read_tokens ??
        usage.cache_read_input_tokens ??
        (
          usage.prompt_tokens_details as
            | Record<string, unknown>
            | undefined
        )?.cached_tokens,
    );
  }
  return {
    id: event.id,
    kind: event.kind,
    model,
    inputTokens,
    outputTokens,
    cacheRead,
    event,
    created_at: event.created_at,
  };
}

export function stateTone(state: string) {
  if (state === "running") return "blue";
  if (["completed", "done"].includes(state)) return "green";
  if (["error", "failed", "interrupted", "blocked", "exhausted"].includes(state))
    return "red";
  return "neutral";
}
