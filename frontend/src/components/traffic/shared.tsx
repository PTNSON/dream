"use client";

import { statusClass } from "@/lib/traffic";
import { cn } from "@/lib/utils";

export async function readJson<T>(input: string, init?: RequestInit): Promise<T> {
  const response = await fetch(input, { cache: "no-store", ...init });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error((data as { detail?: string } | null)?.detail || "Could not load captured traffic.");
  return data as T;
}

const METHOD_COLOR: Record<string, string> = {
  GET: "text-emerald-700 bg-emerald-50",
  POST: "text-blue-700 bg-blue-50",
  PUT: "text-amber-700 bg-amber-50",
  PATCH: "text-violet-700 bg-violet-50",
  DELETE: "text-red-700 bg-red-50",
};
export function MethodTag({ method, className }: { method: string; className?: string }) {
  return (
    <span className={cn("inline-flex w-14 shrink-0 justify-center rounded px-1 py-0.5 font-mono text-[11px] font-semibold", METHOD_COLOR[method] ?? "bg-slate-100 text-slate-600", className)}>
      {method}
    </span>
  );
}

export const STATUS_STYLE: Record<string, { dot: string; text: string; chip: string }> = {
  "2xx": { dot: "bg-emerald-500", text: "text-emerald-700", chip: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
  "3xx": { dot: "bg-blue-500", text: "text-blue-700", chip: "bg-blue-50 text-blue-700 ring-blue-200" },
  "4xx": { dot: "bg-amber-500", text: "text-amber-700", chip: "bg-amber-50 text-amber-700 ring-amber-200" },
  "5xx": { dot: "bg-red-500", text: "text-red-700", chip: "bg-red-50 text-red-700 ring-red-200" },
  none: { dot: "bg-slate-300", text: "text-slate-500", chip: "bg-slate-100 text-slate-600 ring-slate-200" },
};
export function StatusTag({ status }: { status: number | null }) {
  const s = STATUS_STYLE[statusClass(status)];
  return (
    <span className={cn("inline-flex items-center gap-1.5 font-mono text-xs font-semibold", s.text)}>
      <span className={cn("h-2 w-2 rounded-full", s.dot)} />
      {status ?? "—"}
    </span>
  );
}
