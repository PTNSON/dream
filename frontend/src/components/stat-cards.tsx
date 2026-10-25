import { Card, CardContent } from "@/components/ui/card";
import type { Dashboard } from "@/lib/types";
import { ShieldAlert, Target, RefreshCw, Boxes } from "lucide-react";

function Stat({
  icon,
  label,
  value,
  sub,
}: {
  icon: React.ReactNode;
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
}) {
  return (
    <Card>
      <CardContent className="flex items-start gap-3 p-4">
        <div className="mt-0.5 rounded-lg bg-muted p-2 text-muted-foreground">{icon}</div>
        <div className="min-w-0">
          <div className="text-[11px] uppercase tracking-wide text-muted-foreground">{label}</div>
          <div className="mt-0.5 text-2xl font-semibold leading-tight">{value}</div>
          {sub ? <div className="mt-0.5 text-xs text-muted-foreground">{sub}</div> : null}
        </div>
      </CardContent>
    </Card>
  );
}

export function StatCards({ stats, rounds }: { stats: Dashboard["stats"]; rounds: number }) {
  const sev = stats.by_severity;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      <Stat
        icon={<ShieldAlert className="h-4 w-4" />}
        label="Findings"
        value={stats.findings_total}
        sub={
          <span className="flex flex-wrap gap-x-2 gap-y-0.5">
            <span className="text-rose-400">{sev.critical} crit</span>
            <span className="text-red-400">{sev.high} high</span>
            <span className="text-amber-400">{sev.medium} med</span>
            <span className="text-slate-400">{sev.low} low</span>
          </span>
        }
      />
      <Stat
        icon={<Target className="h-4 w-4" />}
        label="Coverage"
        value={`${stats.coverage.pct}%`}
        sub={`${stats.coverage.tested}/${stats.coverage.in_scope} in-scope assets`}
      />
      <Stat
        icon={<RefreshCw className="h-4 w-4" />}
        label="Planner rounds"
        value={rounds}
      />
      <Stat
        icon={<Boxes className="h-4 w-4" />}
        label="Assets"
        value={stats.assets}
        sub={`${stats.facts} facts`}
      />
    </div>
  );
}
