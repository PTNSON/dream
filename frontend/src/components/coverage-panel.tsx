import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Dashboard, Severity } from "@/lib/types";

const SEV_META: { key: Severity; label: string; bar: string; text: string }[] = [
  { key: "critical", label: "Critical", bar: "bg-rose-500", text: "text-rose-400" },
  { key: "high", label: "High", bar: "bg-red-500", text: "text-red-400" },
  { key: "medium", label: "Medium", bar: "bg-amber-500", text: "text-amber-400" },
  { key: "low", label: "Low", bar: "bg-slate-500", text: "text-slate-300" },
];

export function CoveragePanel({ stats }: { stats: Dashboard["stats"] }) {
  const total = stats.findings_total || 1;
  return (
    <div className="flex flex-col gap-3">
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-base">Findings by severity</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2.5">
          {SEV_META.map((s) => {
            const n = stats.by_severity[s.key];
            return (
              <div key={s.key}>
                <div className="mb-1 flex items-center justify-between text-xs">
                  <span className={s.text}>{s.label}</span>
                  <span className="text-muted-foreground">{n}</span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                  <div
                    className={`h-full rounded-full ${s.bar}`}
                    style={{ width: `${(n / total) * 100}%` }}
                  />
                </div>
              </div>
            );
          })}
        </CardContent>
      </Card>
    </div>
  );
}
