import { cn } from "@/lib/utils";
import type { Severity } from "@/lib/types";

const STYLES: Record<Severity, string> = {
  critical: "bg-rose-500/15 text-rose-400 ring-1 ring-inset ring-rose-500/30",
  high: "bg-red-500/10 text-red-400 ring-1 ring-inset ring-red-500/25",
  medium: "bg-amber-500/10 text-amber-400 ring-1 ring-inset ring-amber-500/25",
  low: "bg-slate-500/10 text-slate-300 ring-1 ring-inset ring-slate-500/25",
};

const LABEL: Record<Severity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold",
        STYLES[severity],
      )}
    >
      {LABEL[severity]}
    </span>
  );
}
