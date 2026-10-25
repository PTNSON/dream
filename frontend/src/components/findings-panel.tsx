"use client";

import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { SeverityBadge } from "@/components/severity-badge";
import { cn } from "@/lib/utils";
import type { Finding, Severity } from "@/lib/types";
import { Sparkles, ChevronLeft, ChevronRight } from "lucide-react";
import { formatDistanceToNow } from "date-fns";

const SEV_ORDER: Record<Severity, number> = { critical: 0, high: 1, medium: 2, low: 3 };
const PAGE_SIZE = 10;

function relativeTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  try {
    return formatDistanceToNow(d, { addSuffix: true });
  } catch {
    return "";
  }
}

export function FindingsPanel({ findings }: { findings: Finding[] }) {
  const sorted = React.useMemo(
    () =>
      [...findings].sort(
        (a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity] || b.id - a.id,
      ),
    [findings],
  );

  const totalPages = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE));
  const [page, setPage] = React.useState(1);
  const current = Math.min(page, totalPages);
  const start = (current - 1) * PAGE_SIZE;
  const pageItems = sorted.slice(start, start + PAGE_SIZE);

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="flex items-center gap-2 text-base">
          <Sparkles className="h-4 w-4 text-muted-foreground" />
          Findings
        </CardTitle>
        <span className="text-xs text-muted-foreground">{sorted.length} total</span>
      </CardHeader>
      <CardContent className="p-0">
        <ul className="divide-y divide-border">
          {pageItems.map((f) => (
            <li key={f.id} className="px-4 py-3 transition-colors hover:bg-muted/40">
              <div className="flex items-start gap-3">
                <div className="mt-0.5 shrink-0">
                  <SeverityBadge severity={f.severity} />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline justify-between gap-3">
                    <p className="truncate text-sm font-medium">
                      <span className="mr-1.5 text-muted-foreground">#{f.id}</span>
                      {f.title}
                    </p>
                    <span className="shrink-0 text-xs text-muted-foreground">
                      {relativeTime(f.created_at)}
                    </span>
                  </div>
                  {f.target ? (
                    <p className="mt-0.5 text-xs text-muted-foreground">{f.target}</p>
                  ) : null}
                  <p className={cn("mt-1 text-xs leading-relaxed text-muted-foreground", "line-clamp-2")}>
                    {f.detail}
                  </p>
                </div>
              </div>
            </li>
          ))}
        </ul>
      </CardContent>

      {totalPages > 1 ? (
        <div className="flex items-center justify-between border-t border-border px-4 py-2.5 text-xs text-muted-foreground">
          <span>
            {start + 1}–{Math.min(start + PAGE_SIZE, sorted.length)} of {sorted.length}
          </span>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={current <= 1}
              className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              Prev
            </button>
            <span className="px-1 tabular-nums">
              {current} / {totalPages}
            </span>
            <button
              type="button"
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={current >= totalPages}
              className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-40"
            >
              Next
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      ) : null}
    </Card>
  );
}
