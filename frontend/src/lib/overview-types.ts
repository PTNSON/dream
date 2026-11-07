export type OverviewTask = {
  id: string;
  goal: string;
  description: string | null;
  status: string;
  execution_state: string;
  round_no: number;
  findings: number;
  created_at: string;
  updated_at: string;
  goals_total: number;
  goals_met: number;
  in_flight: number;
  recent_activity: string;
};

export type TokenCounts = { input_tokens: number; output_tokens: number; cache_read_tokens: number; cache_write_tokens: number };
export type TokenDay = TokenCounts & { day: string };

export type Overview = {
  generated_at: string;
  timezone: string;
  period_days: number;
  summary: {
    tasks_total: number;
    running_tasks: number;
    queued_tasks: number;
    completed_tasks: number;
    findings_total: number;
    critical_findings: number;
    high_findings: number;
    assets_total: number;
    tool_calls: number;
    traffic_total: number;
  };
  task_states: { state: string; count: number }[];
  severity: Record<string, number>;
  asset_types: { type: string; count: number }[];
  trend: { day: string; tasks: number; findings: number }[];
  recent_tasks: OverviewTask[];
  recent_findings: { id: string; task_id: string; title: string; severity: string; detail: string; task_goal: string; created_at: string }[];
  activity: { id: string; task_id: string; actor: string; kind: string; summary: string; created_at: string }[];
  activity_counts: Record<string, number>;
  traffic_status: { label: string; count: number }[];
  token_usage: {
    available: boolean;
    model_calls: number;
    measured_calls: number;
    unmetered_calls: number;
    all_time: TokenCounts;
    totals: TokenCounts;
    daily: TokenDay[];
    models: { model: string; totals: TokenCounts; daily: TokenDay[] }[];
  };
  system: {
    profile_count: number;
    profiles_configured: boolean;
    traffic_capture_configured: boolean;
    default_model: string;
    approvals_available: boolean;
    pending_approvals: number | null;
  };
};
