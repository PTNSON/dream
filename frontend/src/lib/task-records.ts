import { textContent, type AgentEvent } from "./task-types";

/** Human-readable text recorded in a model/tool event (model reply, tool output, error message). */
export function recordedText(event: AgentEvent) {
  if (event.kind === "model_error" || event.kind === "tool_error")
    return typeof event.data.message === "string" ? event.data.message : "";
  let message: unknown = event.kind === "tool_end" ? event.data.output : null;
  if (event.kind === "model_response" && Array.isArray(event.data.generations)) message = event.data.generations[0]?.[0];
  if (typeof message === "string") return message;
  if (!message || typeof message !== "object") return "";
  const item = message as Record<string, unknown>;
  const body = item.data && typeof item.data === "object" ? (item.data as Record<string, unknown>) : item;
  const content = textContent(body.content ?? body.text);
  if (event.kind !== "model_response") return content;
  const calls = Array.isArray(body.tool_calls) ? body.tool_calls : [];
  const invalid = Array.isArray(body.invalid_tool_calls) ? body.invalid_tool_calls : [];
  const callName = (call: unknown) =>
    call && typeof call === "object" && "name" in call ? String((call as { name: unknown }).name) : "tool";
  const details = [
    ...(calls.length ? [`Called ${calls.map(callName).join(", ")}`] : []),
    ...(invalid.length ? [`Invalid tool arguments: ${invalid.map(callName).join(", ")}`] : []),
  ];
  return [content, ...details].filter(Boolean).join("\n\n");
}

export function hasInvalidToolCalls(event: AgentEvent) {
  if (event.kind !== "model_response" || !Array.isArray(event.data.generations)) return false;
  const generation = event.data.generations[0];
  if (!Array.isArray(generation)) return false;
  const message = generation[0] as { data?: { invalid_tool_calls?: unknown[] } } | undefined;
  return Array.isArray(message?.data?.invalid_tool_calls) && message.data.invalid_tool_calls.length > 0;
}

export function excerpt(value: unknown, length = 160) {
  try {
    return (typeof value === "string" ? value : (JSON.stringify(value) ?? "")).replaceAll("\n", " ").slice(0, length);
  } catch {
    return "";
  }
}

/** A tool call is one run: its start and end/error events share session + run id. */
export function runKey(event: AgentEvent) {
  return `${event.session_id}:${event.run_id}`;
}
