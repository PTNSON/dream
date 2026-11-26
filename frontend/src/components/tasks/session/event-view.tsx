"use client";

import type { ReactNode } from "react";
import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";
import { MarkdownView } from "@/components/ui";
import { dateTime, type AgentEvent } from "@/lib/task-types";
import { recordedText } from "@/lib/task-records";

/** Plain-language explanations for common tool error types. */
const ERRORS: Record<string, { title: string; hint: string }> = {
  CancelledError: {
    title: "Cancelled before it finished",
    hint: "Usually the intent's time limit ran out, or the task was paused or stopped while this was running.",
  },
  TimeoutError: { title: "Timed out", hint: "The tool did not answer within its time limit." },
  TimeoutExpired: { title: "Timed out", hint: "The command ran longer than the allowed time and was killed." },
  ToolException: { title: "The tool reported an error", hint: "See the message below." },
  ValidationError: { title: "Invalid arguments", hint: "The agent called the tool with arguments it does not accept." },
};

const KIND_LABEL: Record<string, string> = {
  tool_start: "Tool call",
  tool_end: "Tool finished",
  tool_error: "Tool failed",
  model_request: "Request sent to the model",
  model_response: "Model reply",
  model_error: "Model error",
  session_end: "Session ended",
};

const humanize = (key: string) => key.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

/** Tool arguments arrive as an object or as a JSON string. */
function asObject(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) return value as Record<string, unknown>;
  if (typeof value === "string") {
    try {
      const parsed = JSON.parse(value);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
    } catch {
      /* plain string */
    }
  }
  return null;
}

function Code({ children, dark = false }: { children: ReactNode; dark?: boolean }) {
  return (
    <pre
      className={
        dark
          ? "max-h-[45vh] overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-900 px-4 py-3 font-mono text-[12px] leading-relaxed text-slate-100"
          : "max-h-[45vh] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-slate-50 px-4 py-3 font-mono text-[12px] leading-relaxed"
      }
    >
      {children}
    </pre>
  );
}

function Value({ value }: { value: unknown }) {
  if (value === null || value === undefined || value === "") return <span className="text-muted-foreground">—</span>;
  if (typeof value === "string") return value.length > 80 || value.includes("\n") ? <Code>{value}</Code> : <span className="break-all font-mono text-[12.5px]">{value}</span>;
  if (typeof value === "number" || typeof value === "boolean") return <span className="font-mono text-[12.5px]">{String(value)}</span>;
  return <Code>{JSON.stringify(value, null, 2)}</Code>;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{title}</p>
      {children}
    </div>
  );
}

/** What the agent asked the tool to do: commands as a terminal block, other arguments as labelled rows. */
export function ToolInput({ event }: { event: AgentEvent }) {
  const raw = event.data.input ?? event.data;
  const args = asObject(raw);
  if (!args) return <Section title="Input"><Value value={raw} /></Section>;
  const { command, ...rest } = args;
  const entries = Object.entries(rest);
  return (
    <div className="space-y-3">
      {typeof command === "string" && (
        <Section title="Command">
          <Code dark>
            <span className="select-none text-emerald-400">$ </span>
            {command}
          </Code>
        </Section>
      )}
      {entries.length > 0 && (
        <Section title={typeof command === "string" ? "Other arguments" : "Input"}>
          <dl className="divide-y divide-border rounded-lg border border-border">
            {entries.map(([k, v]) => (
              <div key={k} className="grid grid-cols-[140px_1fr] gap-3 px-3 py-2 text-sm">
                <dt className="text-xs text-muted-foreground">{humanize(k)}</dt>
                <dd className="min-w-0">
                  <Value value={v} />
                </dd>
              </div>
            ))}
          </dl>
        </Section>
      )}
      {typeof command !== "string" && !entries.length && <Section title="Input"><span className="text-sm text-muted-foreground">No arguments</span></Section>}
    </div>
  );
}

/** How the tool call ended: plain-language error box, or the output as a terminal block. */
export function ToolResult({
  result, input, onOpenIntent,
}: {
  result?: AgentEvent;
  /** Tool arguments, used to spot outputs that only repeat them. */
  input?: Record<string, unknown> | null;
  onOpenIntent?: (id: string) => void;
}) {
  if (!result)
    return (
      <Section title="Result">
        <p className="flex items-center gap-2 text-sm text-blue-700">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Still running — no result recorded yet.
        </p>
      </Section>
    );
  if (result.kind === "tool_error") {
    const type = String(result.data.type ?? result.data.error_type ?? "Error");
    const message = typeof result.data.message === "string" ? result.data.message : "";
    const known = ERRORS[type];
    return (
      <Section title="Result">
        <div className="space-y-1 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          <p className="flex items-center gap-2 font-medium">
            <AlertCircle className="h-4 w-4" /> {known?.title ?? `Failed: ${type}`}
          </p>
          {known && <p className="text-red-700/90">{known.hint}</p>}
          {message && <p className="whitespace-pre-wrap break-words font-mono text-xs">{message}</p>}
          <p className="text-[11px] text-red-700/70">Error type: {type}</p>
        </div>
      </Section>
    );
  }
  const text = recordedText(result);
  const output = result.data.output;

  // Graph tools answer "[rejected] <reason>" when they refuse a write.
  const rejected = text.match(/^\[rejected\]\s*([\s\S]*)$/);
  if (rejected)
    return (
      <Section title="Result">
        <div className="space-y-1 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          <p className="flex items-center gap-2 font-medium">
            <AlertCircle className="h-4 w-4" /> Rejected
          </p>
          {rejected[1] && <p className="whitespace-pre-wrap break-words">{rejected[1]}</p>}
        </div>
      </Section>
    );

  // add_intent: "intent #N queued: <summary>" → one confirmation line with a link to that worker.
  const queued = text.match(/^intent #(\d+) queued\b/);
  if (queued)
    return (
      <Section title="Result">
        <p className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">
          <CheckCircle2 className="h-4 w-4" /> Intent
          {onOpenIntent ? (
            <button type="button" className="font-mono font-semibold underline-offset-2 hover:underline" onClick={() => onOpenIntent(queued[1])}>
              #{queued[1]}
            </button>
          ) : (
            <span className="font-mono font-semibold">#{queued[1]}</span>
          )}
          queued for a worker
        </p>
      </Section>
    );

  // Other confirmations that only repeat an input text: show just the new part.
  const echoed = (input ? Object.values(input) : []).find((v): v is string => typeof v === "string" && v.length >= 20 && text.includes(v));
  if (echoed) {
    const rest = text.replace(echoed, "").replace(/[:\s]+$/, "").trim();
    if (rest.length <= 120)
      return (
        <Section title="Result">
          <p className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">
            <CheckCircle2 className="h-4 w-4" /> {rest || "Done"}
            <span className="text-xs text-emerald-700/70">(the rest repeats the input above)</span>
          </p>
        </Section>
      );
  }

  return (
    <Section title="Output">
      {text ? <Code dark>{text}</Code> : output !== undefined && output !== "" ? <Value value={output} /> : <span className="text-sm text-muted-foreground">The tool returned no output.</span>}
    </Section>
  );
}

/** Readable view of one step: key facts, then what was sent and what came back. */
export function EventSummary({ event, result, onOpenIntent }: { event: AgentEvent; result?: AgentEvent; onOpenIntent?: (id: string) => void }) {
  const extra = event as AgentEvent & { phase?: string; node_id?: string | null };
  const tool = event.kind.startsWith("tool_");
  const text = recordedText(event);
  const facts: [string, ReactNode][] = [
    ["What", KIND_LABEL[event.kind] ?? humanize(event.kind)],
    ["Agent", event.agent ? humanize(event.agent) : "—"],
    ...(tool ? ([["Tool", <code key="t">{event.tool_name ?? event.name ?? "—"}</code>]] as [string, ReactNode][]) : []),
    ["Time", dateTime(event.created_at)],
    ["Intent", extra.node_id ? `#${extra.node_id}` : "—"],
    ["Phase", extra.phase ?? "—"],
    ["Session", `#${event.session_id}`],
    ["Event", `#${event.id}`],
  ];
  return (
    <div className="space-y-5">
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 rounded-lg border border-border p-4 sm:grid-cols-4">
        {facts.map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-[11px] text-muted-foreground">{label}</dt>
            <dd className="truncate text-sm font-medium">{value}</dd>
          </div>
        ))}
      </dl>
      {event.kind === "tool_start" && (
        <>
          <ToolInput event={event} />
          <ToolResult result={result} input={asObject(event.data.input ?? event.data)} onOpenIntent={onOpenIntent} />
        </>
      )}
      {(event.kind === "tool_end" || event.kind === "tool_error") && <ToolResult result={event} onOpenIntent={onOpenIntent} />}
      {!tool && text && (
        <Section title="Content">
          <MarkdownView value={text} />
        </Section>
      )}
    </div>
  );
}
