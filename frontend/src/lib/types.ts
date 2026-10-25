// Data contract for the dashboard. Keep this in sync with the Python API
// (see src/lib/api.ts). Shapes mirror what dream's Store.report_data() already returns.

export type Severity = "critical" | "high" | "medium" | "low";

export interface SeverityCounts {
  critical: number;
  high: number;
  medium: number;
  low: number;
}

export interface Coverage {
  in_scope: number;
  tested: number;
  pct: number;
}

export interface Finding {
  id: number;
  title: string;
  severity: Severity;
  detail: string;
  target?: string;
  created_at: string; // ISO timestamp
}

export interface TaskSummary {
  id: number;
  goal: string;
  status: string;
  rounds: number;
  findings: number;
  created_at: string;
}

export interface Dashboard {
  task: {
    id: number;
    goal: string;
    status: string; // e.g. "achieved" | "running" | "exhausted"
    rounds: number;
  };
  stats: {
    findings_total: number;
    by_severity: SeverityCounts;
    facts: number;
    assets: number;
    coverage: Coverage;
    workers_running: number;
    workers_total: number;
  };
  findings: Finding[];
}
