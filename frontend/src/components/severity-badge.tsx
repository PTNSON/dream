import { cn } from "@/lib/utils";
import type { Severity } from "@/lib/types";

const STYLES: Record<Severity, string> = {
  critical: "bg-rose-600 text-white ring-1 ring-inset ring-rose-600",
  high: "bg-red-500/15 text-red-700 ring-1 ring-inset ring-red-500/30",
  medium: "bg-amber-500/15 text-amber-700 ring-1 ring-inset ring-amber-500/30",
  low: "bg-blue-500/15 text-blue-700 ring-1 ring-inset ring-blue-500/25",
};

const FALLBACK_STYLE =
  "bg-slate-500/10 text-slate-600 ring-1 ring-inset ring-slate-500/25";

const LABEL: Record<Severity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

export function SeverityBadge({ severity }: { severity: string }) {
  const known = severity in STYLES;
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold capitalize",
        known ? STYLES[severity as Severity] : FALLBACK_STYLE,
      )}
    >
      {known ? LABEL[severity as Severity] : severity}
    </span>
  );
}
