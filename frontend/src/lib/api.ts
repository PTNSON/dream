import type { Dashboard, TaskSummary } from "./types";

// Backend base. Defaults to the local API (docker compose `api` service on :8000).
// Override with NEXT_PUBLIC_API_URL if the API runs elsewhere.
export const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"
).replace(/\/$/, "");

// No mock fallback: callers handle errors and show an empty/error state.
export async function getTasks(): Promise<TaskSummary[]> {
  const res = await fetch(`${API_BASE}/api/tasks`, { cache: "no-store" });
  if (!res.ok) throw new Error(`API ${res.status}`);
  return (await res.json()) as TaskSummary[];
}

export async function getDashboard(taskId?: number): Promise<Dashboard> {
  const qs = taskId ? `?task=${taskId}` : "";
  const res = await fetch(`${API_BASE}/api/dashboard${qs}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`API ${res.status}`);
  return (await res.json()) as Dashboard;
}
