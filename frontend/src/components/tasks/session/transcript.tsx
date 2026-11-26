"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { AlertCircle, Check, ChevronRight, Clock, Loader2, MessageSquareText, Wrench } from "lucide-react";
import { Button, Checkbox, Dialog, Empty, ErrorText, JsonBlock, MarkdownView, StatusPill } from "@/components/ui";
import { taskRequest } from "@/lib/task-client";
import { compactNumber, dateTime, runtime, type AgentEvent, type PageInfo, type Task } from "@/lib/task-types";
import { excerpt, hasInvalidToolCalls, recordedText, runKey } from "@/lib/task-records";
import { cn } from "@/lib/utils";

export type Channel = { key: string; agent: "planner" | "worker"; nodeId?: string; title: string };
type HistorySummary = {
  runs: number;
  state: string;
  started_at: string | null;
  ended_at: string | null;
  models: string[];
  usage: Task["usage"];
};
type EventPage = PageInfo & { events: AgentEvent[]; has_older?: boolean; next_before_id?: string | null; summary: HistorySummary };

/** Latest page first, then polls for newer events; older pages load on request. */
function useChannelEvents(id: string, channel: Channel) {
  const path = `/${id}/agent-history?agent=${channel.agent}${channel.nodeId ? `&node_id=${channel.nodeId}` : ""}`;
  const [rows, setRows] = useState<AgentEvent[]>([]);
  const [summary, setSummary] = useState<HistorySummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [older, setOlder] = useState(false);
  const requestOlder = useRef<() => void>(() => {});
  useEffect(() => {
    const controller = new AbortController();
    let busy = false, first = true, after = "0", before: string | null = null;
    setRows([]);
    setSummary(null);
    setError(null);
    setOlder(false);
    setLoading(true);
    const load = async (history = false) => {
      if (busy || controller.signal.aborted) return;
      busy = true;
      setLoading(true);
      try {
        const query = first ? "latest=true" : history ? `before_id=${before}` : `after_id=${after}`;
        const result = await taskRequest<EventPage>(`${path}&limit=100&${query}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setRows((old) =>
          [...new Map([...old, ...result.events].map((e) => [e.id, e])).values()].sort((a, b) => (BigInt(a.id) < BigInt(b.id) ? -1 : 1)),
        );
        setSummary(result.summary);
        if (first || history) {
          before = result.next_before_id ?? null;
          setOlder(result.has_older ?? false);
        }
        if (!history && result.events.length) after = result.events[result.events.length - 1].id;
        first = false;
        setError(null);
      } catch (e) {
        if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load transcript.");
      } finally {
        busy = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    requestOlder.current = () => void load(true);
    void load();
    const timer = setInterval(() => !document.hidden && void load(), 3000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [path]);
  return { rows, summary, error, loading, older, loadOlder: () => requestOlder.current() };
}

export function Transcript({ id, channel }: { id: string; channel: Channel }) {
  const events = useChannelEvents(id, channel);
  const [inspect, setInspect] = useState<AgentEvent | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [follow, setFollow] = useState(true);
  const [showRequests, setShowRequests] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  const oldHeight = useRef<number | null>(null);

  const ends = new Map(events.rows.filter((e) => e.kind === "tool_end" || e.kind === "tool_error").map((e) => [runKey(e), e]));
  const starts = new Set(events.rows.filter((e) => e.kind === "tool_start").map(runKey));
  // A tool start is shown together with its result; orphan results, model text and errors stand alone.
  const visible = events.rows.filter(
    (e) =>
      showRequests ||
      e.kind === "tool_start" ||
      ((e.kind === "tool_end" || e.kind === "tool_error") && !starts.has(runKey(e))) ||
      e.kind === "model_error" ||
      (e.kind === "model_response" && !!recordedText(e)),
  );

  useLayoutEffect(() => {
    if (!scroll.current) return;
    if (oldHeight.current !== null) {
      scroll.current.scrollTop += scroll.current.scrollHeight - oldHeight.current;
      oldHeight.current = null;
    } else if (follow) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [events.rows.length, follow]);

  const meta = events.summary;
  const toggle = (key: string) =>
    setOpen((s) => {
      const next = new Set(s);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  return (
    <section className="flex h-full min-h-0 flex-col" aria-label={`${channel.agent} transcript`}>
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
        <strong className="min-w-0 flex-1 truncate text-sm" title={channel.title}>
          {channel.title}
        </strong>
        {meta?.models.length ? (
          <span className="rounded-full bg-violet-50 px-2 py-0.5 text-[11px] font-medium text-violet-700" title={meta.models.join(", ")}>
            {meta.models.length === 1 ? meta.models[0] : "Multiple models"}
          </span>
        ) : null}
        {meta?.usage && (
          <span className="flex gap-3 text-[11px] text-muted-foreground">
            <span>in <b className="text-foreground">{compactNumber(meta.usage.input_tokens)}</b></span>
            <span>cache <b className="text-foreground">{compactNumber(meta.usage.cache_read_tokens)}</b></span>
            <span>out <b className="text-foreground">{compactNumber(meta.usage.output_tokens)}</b></span>
          </span>
        )}
        {meta?.started_at && (
          <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground" title={`Started ${dateTime(meta.started_at)}`}>
            <Clock className="h-3 w-3" />
            {runtime(meta.started_at, meta.ended_at)}
          </span>
        )}
        {meta?.state === "running" && <StatusPill value="running" />}
      </div>
      {events.error && (
        <div className="px-4 pt-2">
          <ErrorText message={events.error} />
        </div>
      )}

      <div ref={scroll} className="min-h-0 flex-1 overflow-y-auto bg-muted/30 px-4 py-3">
        {events.older && (
          <div className="mb-3 flex justify-center">
            <Button
              size="xs"
              disabled={events.loading}
              onClick={() => {
                setFollow(false);
                oldHeight.current = scroll.current?.scrollHeight ?? null;
                events.loadOlder();
              }}
            >
              ↑ Earlier history
            </Button>
          </div>
        )}
        <ol className="space-y-1.5">
          {visible.map((event) => {
            const result = event.kind === "tool_start" ? ends.get(runKey(event)) : undefined;
            const record = result ?? event;
            const tool = event.kind.startsWith("tool_");
            const text = recordedText(event);
            const failed = record.kind.includes("error") || hasInvalidToolCalls(event);
            const awaiting = tool && !result && event.kind === "tool_start";
            const args = tool ? excerpt(event.data.input ?? event.data.output) : "";
            const name = event.tool_name ?? event.name ?? "Tool";
            const summary = tool ? name : text.replaceAll("**", "").replaceAll("`", "") || event.kind.replaceAll("_", " ");
            const expanded = open.has(event.id);
            return (
              <li
                key={event.id}
                className={cn(
                  "overflow-hidden rounded-md border bg-card",
                  failed ? "border-red-200" : tool ? "border-border" : "border-violet-100",
                )}
              >
                <button
                  className="flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-muted/50"
                  aria-expanded={expanded}
                  onClick={() => toggle(event.id)}
                >
                  <ChevronRight className={cn("h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform", expanded && "rotate-90")} />
                  {tool ? (
                    <Wrench className="h-3.5 w-3.5 shrink-0 text-blue-600" />
                  ) : (
                    <MessageSquareText className="h-3.5 w-3.5 shrink-0 text-violet-600" />
                  )}
                  <span className="min-w-0 flex-1 truncate text-[13px]" title={summary}>
                    <span className={tool ? "font-mono font-medium" : ""}>{summary}</span>
                    {tool && args && <span className="ml-2 font-mono text-xs text-muted-foreground">{args}</span>}
                  </span>
                  <span
                    className={cn("shrink-0", failed ? "text-danger" : awaiting ? "text-blue-600" : "text-emerald-600")}
                    title={failed ? "Recorded error" : awaiting ? "Awaiting recorded result" : "Recorded successfully"}
                  >
                    {failed ? <AlertCircle className="h-3.5 w-3.5" /> : awaiting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                  </span>
                </button>
                {expanded && (
                  <div className="space-y-3 border-t border-border px-4 py-3">
                    {text && <MarkdownView value={text} />}
                    {result && recordedText(result) && <MarkdownView value={recordedText(result)} />}
                    <p className="text-[11px] text-muted-foreground">
                      Recorded {dateTime(event.created_at)} · Run #{event.session_id} · Event #{event.id}
                    </p>
                    {tool && (
                      <JsonBlock
                        value={{
                          arguments: event.data.input ?? event.data,
                          result: result?.data ?? (event.kind !== "tool_start" ? event.data : undefined),
                        }}
                      />
                    )}
                    <Button size="xs" onClick={() => setInspect(event)}>
                      Inspect original record
                    </Button>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
        {!visible.length && (
          <Empty title={events.loading ? "Loading transcript…" : events.error ? "Transcript unavailable" : "No recorded activity yet"}>
            Planner and worker output appears here as it is recorded.
          </Empty>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-4 border-t border-border bg-card px-4 py-2 text-xs">
        <Checkbox checked={follow} onChange={setFollow} label="Follow latest" />
        <Checkbox checked={showRequests} onChange={setShowRequests} label="Show model requests" />
        <span className="ml-auto text-muted-foreground">
          {events.rows.length} records loaded{events.older ? " · Earlier history available" : ""}
        </span>
      </div>

      <Dialog
        open={Boolean(inspect)}
        onOpenChange={(v) => !v && setInspect(null)}
        size="sheet"
        title={`Recorded event #${inspect?.id ?? ""}`}
        description="Original event metadata and data."
      >
        {inspect && <JsonBlock value={inspect} />}
      </Dialog>
    </section>
  );
}
