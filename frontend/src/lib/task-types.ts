export type Task = {
  id: string | number;
  goal: string;
  description: string;
  status: string;
  round_no?: number;
  created_at: string;
  admission_state: string | null;
  execution_state: string | null;
  workers?: number;
  mode?: string;
  phase?: string;
  run_state?: string;
  queue_position?: number | null;
  error?: string | null;
  started_at?: string | null;
  ended_at?: string | null;
  deadline_at?: string | null;
  control_reason?: string | null;
  control_action?: string | null;
  source_task_ids?: string[];
  goals_total?: number;
  goals_met?: number;
  in_flight?: number;
  running_workers?: number;
  findings?: number;
  critical?: number;
  high?: number;
  medium?: number;
  low?: number;
  tool_calls?: number;
  recent_activity?: string | null;
  usage?: {
    input_tokens: number;
    output_tokens: number;
    cache_read_tokens: number;
    measured_calls: number;
  } | null;
};
export type Node = {
  id: string;
  kind: string;
  state: string;
  label?: string;
  payload?: Record<string, unknown> | null;
  created_at?: string;
  severity?: string | null;
};
export function taskNodeTitle(node: Node) {
  return String(
    node.label ??
      node.payload?.title ??
      node.payload?.summary ??
      node.payload?.text ??
      node.payload?.goal ??
      node.payload?.description ??
      `${node.kind} #${node.id}`,
  );
}
export function taskNodeSeverity(node: Node) {
  return String(node.severity ?? node.payload?.severity ?? "Unrated");
}
export type AgentEvent = {
  id: string;
  session_id: string;
  agent?: string;
  kind: string;
  name: string | null;
  tool_name?: string;
  data: Record<string, unknown>;
  created_at: string;
  log_complete?: boolean;
  run_id?: string;
};
export type Session = {
  id: string;
  agent: string;
  phase: string;
  state: string;
  log_complete: boolean;
  created_at: string;
  ended_at: string | null;
  node_id?: string | null;
};

export function compactNumber(value: number) {
  return new Intl.NumberFormat("en", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}
export function runtime(start?: string | null, end?: string | null) {
  if (!start) return "—";
  const seconds = Math.max(
    0,
    Math.floor(
      ((end ? new Date(end).getTime() : Date.now()) -
        new Date(start).getTime()) /
        1000,
    ),
  );
  if (!Number.isFinite(seconds)) return "—";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}
export type Conversation = { id: string; title: string; created_at: string };
export type ChatTurn = {
  id: string;
  message: string;
  reply: unknown;
  state: string;
  error?: string;
  created_at: string;
};
export type PageInfo = { has_more: boolean; next_after_id: string | null };
export type PageData = PageInfo & Record<string, unknown>;

export const statusLabels: Record<string, string> = {
  draft: "Draft",
  ready: "Ready",
  queued: "Queued",
  running: "Running",
  pausing: "Pausing",
  paused: "Paused",
  stopping: "Stopping",
  achieved: "Completed",
  completed: "Completed",
  stopped: "Stopped",
  cancelled: "Cancelled",
  interrupted: "Interrupted",
  failed: "Failed",
  timeout: "Timed out",
  stalled: "Stalled",
  open: "Open",
  met: "Met",
  done: "Done",
  in_progress: "In progress",
  blocked: "Blocked",
  exhausted: "Exhausted",
  model_request: "Model request",
  model_response: "Model response",
  model_error: "Model error",
  tool_start: "Tool started",
  tool_end: "Tool finished",
  tool_error: "Tool error",
};
export function taskState(task: Task) {
  return task.status !== "open"
    ? task.status
    : (task.execution_state ?? task.admission_state ?? "ready");
}
export function taskActions(task: Task): string[] {
  if (task.status !== "open") return [];
  const state = taskState(task);
  if (state === "running") return ["pause", "stop"];
  if (state === "paused") return ["resume", "stop"];
  if (state === "queued") return ["queue"];
  if (["pausing", "stopping"].includes(state)) return [];
  if (["draft", "ready", "interrupted", "cancelled", "failed"].includes(state))
    return ["start"];
  return [];
}
export function dateTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : new Intl.DateTimeFormat("en-GB", {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(date);
}
export function textContent(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value))
    return value
      .map((part) =>
        typeof part === "string"
          ? part
          : part && typeof part === "object" && "text" in part
            ? String(part.text)
            : "",
      )
      .filter(Boolean)
      .join("\n");
  return "";
}
