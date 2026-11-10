import type { AgentConfig } from "@/lib/system-types";
const labels: Record<string, string> = {
  mainagent: "Main Agent",
  goals: "Goal decomposition",
  planner: "Planner",
  worker: "Worker",
  reporter: "Reporter",
  retester: "Retester",
};
export const descriptions: Record<string, string> = {
  mainagent: "Interactive task guidance and operator instructions.",
  goals: "Turns the task objective into goals, scope and constraints.",
  planner: "Assesses collected evidence and dispatches work intents.",
  worker: "Investigates an intent and returns facts, findings and evidence.",
  reporter: "Writes finding reports from recorded evidence.",
  retester: "Rechecks findings against the target and records the outcome.",
};
export const agentLabel = (a: {
  key: string;
  name: string;
  builtin: boolean;
}) =>
  a.builtin && a.name.replace(/\s/g, "").toLowerCase() === a.key
    ? (labels[a.key] ?? a.name)
    : a.name;
export function configBody(a: AgentConfig): AgentConfig {
  return {
    name: a.name,
    description: a.description,
    enabled: a.enabled,
    profile_key: a.profile_key,
    max_turns: a.max_turns,
    run_seconds: a.run_seconds,
    max_parallel: a.max_parallel,
  };
}
