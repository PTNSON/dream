"use client";

import { useState, type ReactNode } from "react";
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

function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{title}</p>
        {action}
      </div>
      {children}
    </div>
  );
}

const STATUS_REASON: Record<number, string> = {
  200: "OK", 201: "Created", 202: "Accepted", 204: "No Content",
  301: "Moved Permanently", 302: "Found", 304: "Not Modified", 307: "Temporary Redirect", 308: "Permanent Redirect",
  400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
  409: "Conflict", 422: "Unprocessable Entity", 429: "Too Many Requests",
  500: "Internal Server Error", 502: "Bad Gateway", 503: "Service Unavailable",
};

function formatHttpRequest(args: Record<string, unknown>): string | null {
  if (typeof args.url !== "string" || !/^https?:\/\//i.test(args.url)) return null;
  let path = args.url;
  let host = "";
  try {
    const u = new URL(args.url);
    host = u.host;
    const params = asObject(args.params);
    if (params) {
      for (const [k, v] of Object.entries(params)) {
        if (v !== undefined && v !== null) u.searchParams.set(k, String(v));
      }
    }
    path = (u.pathname || "/") + u.search;
  } catch {
    return null;
  }
  const method = String(args.method ?? "GET").toUpperCase();
  const lines = [`${method} ${path} HTTP/1.1`];
  const headers = asObject(args.headers) ?? {};
  const hasHost = Object.keys(headers).some((k) => k.toLowerCase() === "host");
  if (host && !hasHost) lines.push(`Host: ${host}`);
  for (const [k, v] of Object.entries(headers)) {
    if (v !== undefined && v !== null) lines.push(`${k}: ${String(v)}`);
  }
  let body = "";
  if (args.json !== undefined && args.json !== null) {
    if (!Object.keys(headers).some((k) => k.toLowerCase() === "content-type")) {
      lines.push("Content-Type: application/json");
    }
    body = JSON.stringify(args.json, null, 2);
  } else if (args.data !== undefined && args.data !== null) {
    body = typeof args.data === "string" ? args.data : JSON.stringify(args.data, null, 2);
  } else if (args.body !== undefined && args.body !== null) {
    body = typeof args.body === "string" ? args.body : JSON.stringify(args.body, null, 2);
  }
  return body ? `${lines.join("\n")}\n\n${body}` : lines.join("\n");
}

function parseLooseHttpOutput(raw: unknown): { status: number; headers: Record<string, unknown> | null; body: string } | null {
  const obj = asObject(raw);
  if (obj && typeof obj.status === "number") {
    let body = "";
    if (typeof obj.body === "string") body = obj.body;
    else if (obj.body && typeof obj.body === "object") body = JSON.stringify(obj.body, null, 2);
    return { status: obj.status, headers: asObject(obj.headers), body };
  }
  if (typeof raw !== "string") return null;
  const statusMatch = raw.match(/"status"\s*:\s*(\d{3})/);
  if (!statusMatch) return null;
  const status = Number(statusMatch[1]);
  let headers: Record<string, unknown> | null = null;
  const headersMatch = raw.match(/"headers"\s*:\s*(\{[\s\S]*?\})\s*,\s*"body"/);
  if (headersMatch) headers = asObject(headersMatch[1]);
  let body = "";
  const bodyIdx = raw.search(/"body"\s*:\s*"/);
  if (bodyIdx !== -1) {
    let slice = raw.slice(bodyIdx).replace(/^"body"\s*:\s*"/, "");
    slice = slice.replace(/"\s*\}\s*$/, "");
    body = slice.replace(/\\"/g, '"').replace(/\\n/g, "\n").replace(/\\r/g, "\r").replace(/\\t/g, "\t").replace(/\\\\/g, "\\");
  }
  return { status, headers, body };
}

function formatHttpResponse(raw: unknown): string | null {
  const parsed = parseLooseHttpOutput(raw);
  if (!parsed) return null;
  const reason = STATUS_REASON[parsed.status] ? ` ${STATUS_REASON[parsed.status]}` : "";
  const lines = [`HTTP/1.1 ${parsed.status}${reason}`];
  if (parsed.headers) {
    for (const [k, v] of Object.entries(parsed.headers)) {
      if (v !== undefined && v !== null) lines.push(`${k}: ${String(v)}`);
    }
  }
  let body = parsed.body;
  if (body) {
    try {
      const jsonBody = JSON.parse(body);
      if (typeof jsonBody === "object" && jsonBody !== null) body = JSON.stringify(jsonBody, null, 2);
    } catch {
      /* keep unescaped text/HTML body (or truncated JSON) as-is */
    }
  }
  return body ? `${lines.join("\n")}\n\n${body}` : lines.join("\n");
}

function ModeToggle({ mode, onChange }: { mode: "http" | "raw"; onChange: (m: "http" | "raw") => void }) {
  return (
    <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5 text-[11px]">
      {(["http", "raw"] as const).map((m) => (
        <button
          key={m}
          type="button"
          onClick={() => onChange(m)}
          className={`rounded px-1.5 py-0.5 font-medium uppercase transition ${
            mode === m ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
          }`}
        >
          {m}
        </button>
      ))}
    </div>
  );
}

/** What the agent asked the tool to do: commands as a terminal block, HTTP requests as raw HTTP, other arguments as labelled rows. */
export function ToolInput({ event }: { event: AgentEvent }) {
  const [mode, setMode] = useState<"http" | "raw">("http");
  const raw = event.data.input ?? event.data;
  const args = asObject(raw);
  if (!args) return <Section title="Input"><Value value={raw} /></Section>;
  const httpReq = event.tool_name === "WebRequest" || (typeof args.url === "string" && /^https?:\/\//i.test(args.url))
    ? formatHttpRequest(args)
    : null;
  if (httpReq && mode === "http") {
    return (
      <Section title="Input" action={<ModeToggle mode={mode} onChange={setMode} />}>
        <Code>{httpReq}</Code>
      </Section>
    );
  }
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
        <Section title={typeof command === "string" ? "Other arguments" : "Input"} action={httpReq ? <ModeToggle mode={mode} onChange={setMode} /> : undefined}>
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
  const [mode, setMode] = useState<"http" | "raw">("http");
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

  const httpRes = formatHttpResponse(text || output);
  return (
    <Section title="Output" action={httpRes ? <ModeToggle mode={mode} onChange={setMode} /> : undefined}>
      {httpRes && mode === "http" ? (
        <Code dark>{httpRes}</Code>
      ) : text ? (
        <Code dark>{text}</Code>
      ) : output !== undefined && output !== "" ? (
        <Value value={output} />
      ) : (
        <span className="text-sm text-muted-foreground">The tool returned no output.</span>
      )}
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
