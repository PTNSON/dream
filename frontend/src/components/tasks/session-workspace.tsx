"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import * as Accordion from "@radix-ui/react-accordion";
import * as Tabs from "@radix-ui/react-tabs";
import { BrainIcon } from "@phosphor-icons/react/dist/csr/Brain";
import { RobotIcon } from "@phosphor-icons/react/dist/csr/Robot";
import { UserCircleIcon } from "@phosphor-icons/react/dist/csr/UserCircle";
import { ClockCounterClockwiseIcon } from "@phosphor-icons/react/dist/csr/ClockCounterClockwise";
import { CaretRightIcon } from "@phosphor-icons/react/dist/csr/CaretRight";
import { WrenchIcon } from "@phosphor-icons/react/dist/csr/Wrench";
import { ChatTextIcon } from "@phosphor-icons/react/dist/csr/ChatText";
import { CheckIcon } from "@phosphor-icons/react/dist/csr/Check";
import { CheckCircleIcon } from "@phosphor-icons/react/dist/csr/CheckCircle";
import { WarningCircleIcon } from "@phosphor-icons/react/dist/csr/WarningCircle";
import { CircleNotchIcon } from "@phosphor-icons/react/dist/csr/CircleNotch";
import { PlusIcon } from "@phosphor-icons/react/dist/csr/Plus";
import { ClockIcon } from "@phosphor-icons/react/dist/csr/Clock";
import { taskRequest, useTaskPages, useTaskResource } from "@/lib/task-client";
import {
  dateTime,
  runtime,
  compactNumber,
  taskNodeTitle,
  taskState,
  type AgentEvent,
  type Conversation,
  type Node,
  type Task,
  type PageInfo,
} from "@/lib/task-types";
import {
  TaskButton,
  TaskCheckbox,
  TaskDialog,
  TaskEmpty,
  TaskError,
  TaskStatus,
} from "./task-ui";
import {
  RecordedJSON,
  TaskActivity,
  TaskMarkdown,
  recordedText,
} from "./task-panels";
import { TaskChat } from "./task-chat";
import styles from "./workspace.module.css";

type Channel = {
  key: string;
  agent: "planner" | "worker";
  nodeId?: string;
  title: string;
};
type HistorySummary = {
  runs: number;
  state: string;
  started_at: string | null;
  ended_at: string | null;
  models: string[];
  usage: Task["usage"];
};
type EventPage = PageInfo & {
  events: AgentEvent[];
  has_older?: boolean;
  next_before_id?: string | null;
  summary: HistorySummary;
};

function useChannelEvents(id: string, channel: Channel) {
  const path =
    "/" +
    id +
    "/agent-history?agent=" +
    channel.agent +
    (channel.nodeId ? "&node_id=" + channel.nodeId : "");
  const [rows, setRows] = useState<AgentEvent[]>([]),
    [summary, setSummary] = useState<HistorySummary | null>(null),
    [error, setError] = useState<string | null>(null),
    [loading, setLoading] = useState(true),
    [older, setOlder] = useState(false);
  const requestOlder = useRef<() => void>(() => {});
  useEffect(() => {
    const controller = new AbortController();
    let busy = false,
      first = true,
      after = "0",
      before: string | null = null;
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
        const query = first
          ? "latest=true"
          : history
            ? "before_id=" + before
            : "after_id=" + after;
        const result = await taskRequest<EventPage>(
          path + "&limit=100&" + query,
          { signal: controller.signal },
        );
        if (controller.signal.aborted) return;
        setRows((old) =>
          [
            ...new Map(
              [...old, ...result.events].map((event) => [event.id, event]),
            ).values(),
          ].sort((a, b) => (BigInt(a.id) < BigInt(b.id) ? -1 : 1)),
        );
        setSummary(result.summary);
        if (first || history) {
          before = result.next_before_id ?? null;
          setOlder(result.has_older ?? false);
        }
        if (!history && result.events.length)
          after = result.events[result.events.length - 1].id;
        first = false;
        setError(null);
      } catch (e) {
        if (!controller.signal.aborted)
          setError(
            e instanceof Error ? e.message : "Could not load transcript.",
          );
      } finally {
        busy = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    requestOlder.current = () => void load(true);
    void load();
    const timer = setInterval(() => {
      if (!document.hidden) void load();
    }, 3000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [path]);
  return {
    rows,
    summary,
    error,
    loading,
    older,
    loadOlder: () => requestOlder.current(),
  };
}
function runKey(event: AgentEvent) {
  return event.session_id + ":" + event.run_id;
}
function excerpt(value: unknown) {
  try {
    return (typeof value === "string" ? value : (JSON.stringify(value) ?? ""))
      .replaceAll("\n", " ")
      .slice(0, 160);
  } catch {
    return "";
  }
}
function hasInvalidToolCalls(event: AgentEvent) {
  if (event.kind !== "model_response" || !Array.isArray(event.data.generations))
    return false;
  const generation = event.data.generations[0];
  if (!Array.isArray(generation)) return false;
  const message = generation[0] as { data?: { invalid_tool_calls?: unknown[] } } | undefined;
  return Array.isArray(message?.data?.invalid_tool_calls) &&
    message.data.invalid_tool_calls.length > 0;
}
function ChannelTranscript({ id, channel }: { id: string; channel: Channel }) {
  const events = useChannelEvents(id, channel),
    [selected, setSelected] = useState<AgentEvent | null>(null),
    [follow, setFollow] = useState(true),
    [showRequests, setShowRequests] = useState(false);
  const scroll = useRef<HTMLDivElement>(null),
    oldHeight = useRef<number | null>(null);
  const ends = new Map(
    events.rows
      .filter((e) => e.kind === "tool_end" || e.kind === "tool_error")
      .map((e) => [runKey(e), e]),
  );
  const starts = new Set(
    events.rows.filter((e) => e.kind === "tool_start").map(runKey),
  );
  const visible = events.rows.filter(
    (e) =>
      showRequests ||
      e.kind === "tool_start" ||
      ((e.kind === "tool_end" || e.kind === "tool_error") &&
        !starts.has(runKey(e))) ||
      e.kind === "model_error" ||
      (e.kind === "model_response" && !!recordedText(e)),
  );
  useLayoutEffect(() => {
    if (!scroll.current) return;
    if (oldHeight.current !== null) {
      scroll.current.scrollTop +=
        scroll.current.scrollHeight - oldHeight.current;
      oldHeight.current = null;
    } else if (follow) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [events.rows.length, follow]);
  const meta = events.summary;
  return (
    <section
      className={styles.transcript}
      aria-label={channel.agent + " transcript"}
    >
      <div className={styles.sessionLogHeader}>
        <strong className={styles.sessionLogTitle} title={channel.title}>
          {channel.title}
        </strong>
        {meta?.models.length ? (
          <span className={styles.modelChip} title={meta.models.join(", ")}>
            {meta.models.length === 1 ? meta.models[0] : "Multiple models"}
          </span>
        ) : null}
        {events.older && (
          <TaskButton
            className={styles.historyButton}
            disabled={events.loading}
            onClick={() => {
              setFollow(false);
              oldHeight.current = scroll.current?.scrollHeight ?? null;
              events.loadOlder();
            }}
          >
            ↑ Earlier history
          </TaskButton>
        )}
        <div className={styles.channelMetrics}>
          {meta?.usage && (
            <>
              <span>
                input <b>{compactNumber(meta.usage.input_tokens)}</b>
              </span>
              <span>
                cache <b>{compactNumber(meta.usage.cache_read_tokens)}</b>
              </span>
              <span>
                output <b>{compactNumber(meta.usage.output_tokens)}</b>
              </span>
            </>
          )}
          {meta?.started_at && (
            <span title={"Started " + dateTime(meta.started_at)}>
              <ClockIcon size={12} />
              {runtime(meta.started_at, meta.ended_at)}
            </span>
          )}
          {meta?.state === "running" && <TaskStatus value="running" />}
        </div>
      </div>
      <TaskError message={events.error} />
      <div className={styles.transcriptScroll} ref={scroll}>
        <Accordion.Root type="multiple" className={styles.executionReplay}>
          {visible.map((event) => {
            const result =
              event.kind === "tool_start" ? ends.get(runKey(event)) : undefined;
            const record = result ?? event,
              tool = event.kind.startsWith("tool_"),
              text = recordedText(event),
              failed = record.kind.includes("error") || hasInvalidToolCalls(event);
            const args = tool
              ? excerpt(event.data.input ?? event.data.output)
              : "";
            const name = event.tool_name ?? event.name ?? "Tool";
            const summary = tool
              ? name
              : text.replaceAll("**", "").replaceAll("`", "") ||
                event.kind.replaceAll("_", " ");
            return (
              <Accordion.Item
                key={event.id}
                value={event.id}
                className={styles.logItem}
                data-error={failed}
              >
                <Accordion.Header>
                  <Accordion.Trigger className={styles.logTrigger}>
                    <CaretRightIcon
                      size={12}
                      className={styles.logChevron}
                      aria-hidden="true"
                    />
                    {tool ? (
                      <WrenchIcon
                        size={13}
                        className={styles.toolGlyph}
                        aria-hidden="true"
                      />
                    ) : (
                      <ChatTextIcon size={13} aria-hidden="true" />
                    )}
                    <span className={styles.logLine} title={summary}>
                      <span className={tool ? styles.toolName : undefined}>
                        {summary}
                      </span>
                      {tool && args && <small>{args}</small>}
                    </span>
                    <span
                      className={styles.logOutcome}
                      data-error={failed}
                      title={
                        failed
                          ? "Recorded error"
                          : tool && !result && event.kind === "tool_start"
                            ? "Awaiting recorded result"
                            : "Recorded successfully"
                      }
                    >
                      {failed ? (
                        <WarningCircleIcon size={13} />
                      ) : tool && !result && event.kind === "tool_start" ? (
                        <CircleNotchIcon size={13} />
                      ) : (
                        <CheckIcon size={13} />
                      )}
                    </span>
                  </Accordion.Trigger>
                </Accordion.Header>
                <Accordion.Content className={styles.logContent}>
                  {text && <TaskMarkdown value={text} />}
                  {result && recordedText(result) && (
                    <TaskMarkdown value={recordedText(result)} />
                  )}
                  <div className={styles.logRecordMeta}>
                    Recorded {dateTime(event.created_at)} · Run #
                    {event.session_id} · Event #{event.id}
                  </div>
                  {tool && (
                    <RecordedJSON
                      value={{
                        arguments: event.data.input ?? event.data,
                        result:
                          result?.data ??
                          (event.kind !== "tool_start"
                            ? event.data
                            : undefined),
                      }}
                    />
                  )}
                  <TaskButton onClick={() => setSelected(event)}>
                    Inspect original record
                  </TaskButton>
                </Accordion.Content>
              </Accordion.Item>
            );
          })}
        </Accordion.Root>
        {!visible.length && (
          <TaskEmpty
            title={
              events.loading
                ? "Loading transcript…"
                : events.error
                  ? "Transcript unavailable"
                  : "No recorded activity yet"
            }
          >
            Planner and worker output appears here as it is recorded.
          </TaskEmpty>
        )}
      </div>
      <div className={styles.replayFooter}>
        <TaskCheckbox
          checked={follow}
          onCheckedChange={setFollow}
          label="Follow latest"
        />
        <TaskCheckbox
          checked={showRequests}
          onCheckedChange={setShowRequests}
          label="Show model requests"
        />
        <span>
          {events.rows.length} records loaded
          {events.older ? " · Earlier history available" : ""}
        </span>
      </div>
      <TaskDialog
        open={!!selected}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
        title={"Recorded event #" + (selected?.id ?? "")}
        description="Original event metadata and data; execution rounds remain available here."
        sheet
      >
        {selected && <RecordedJSON value={selected} />}
      </TaskDialog>
    </section>
  );
}
function WorkerState({ state }: { state: string }) {
  return (
    <span className={styles.workerChannelStatus} data-status={state}>
      {state === "done" || state === "completed" ? (
        <CheckCircleIcon size={14} />
      ) : ["interrupted", "exhausted", "failed", "error", "blocked"].includes(
          state,
        ) ? (
        <WarningCircleIcon size={14} />
      ) : (
        <CircleNotchIcon size={14} />
      )}
    </span>
  );
}
export function SessionWorkspace({ id, task }: { id: string; task: Task }) {
  const [selected, setSelected] = useState("planner"),
    [cursors, setCursors] = useState(["0"]),
    [creating, setCreating] = useState(false),
    [error, setError] = useState<string | null>(null),
    [created, setCreated] = useState<Conversation | null>(null);
  const lock = useRef(false);
  const conversations = useTaskPages<Conversation>(
    "/" + id + "/chat/conversations?limit=100",
    "conversations",
  );
  const mainSessions = [
    ...new Map(
      [...conversations.rows, ...(created ? [created] : [])].map((c) => [
        c.id,
        c,
      ]),
    ).values(),
  ].sort((a, b) => (BigInt(a.id) < BigInt(b.id) ? -1 : 1));
  const workerQuery = new URLSearchParams({ kind: "intent", limit: "100" });
  if (cursors[cursors.length - 1] === "0") workerQuery.set("latest", "true");
  else workerQuery.set("before_id", cursors[cursors.length - 1]);
  const workers = useTaskResource<
    PageInfo & { nodes: Node[]; next_before_id?: string | null }
  >("/" + id + "/nodes?" + workerQuery);
  const summary = useTaskResource<Task>("/" + id + "/summary");
  const workerId = selected.startsWith("worker:") ? selected.slice(7) : null;
  const worker = useTaskResource<Node>(
    workerId ? "/" + id + "/nodes/" + workerId : null,
  );
  const mainId = selected.startsWith("main:") ? selected.slice(5) : undefined;
  const mainIndex = mainSessions.findIndex((c) => c.id === mainId);
  const mainTitle =
    mainIndex >= 0 ? "Main Agent · Session #" + (mainIndex + 1) : "Main Agent";
  const usage = summary.data?.usage;
  async function newMain() {
    if (lock.current) return;
    lock.current = true;
    setCreating(true);
    setError(null);
    try {
      const result = await taskRequest<Conversation>(
        "/" + id + "/chat/conversations",
        { method: "POST", body: JSON.stringify({ title: "MainAgent" }) },
      );
      setCreated({ ...result, id: String(result.id) });
      setSelected("main:" + result.id);
      conversations.reload();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Could not create conversation.",
      );
      conversations.reload();
    } finally {
      lock.current = false;
      setCreating(false);
    }
  }
  const channel: Channel = workerId
    ? {
        key: selected,
        agent: "worker",
        nodeId: workerId,
        title:
          "Worker #" +
          workerId +
          (worker.data ? " · " + taskNodeTitle(worker.data) : ""),
      }
    : {
        key: "planner",
        agent: "planner",
        title: "Planner · Situation assessment",
      };
  return (
    <Tabs.Root
      value={selected}
      onValueChange={setSelected}
      orientation="vertical"
      activationMode="automatic"
      className={styles.sessionWorkspace}
    >
      <aside className={styles.sessionNav} aria-label="Agent sessions">
        <div className={styles.sessionNavHeader}>
          <span>Sessions</span>
          <span
            className={styles.subtle}
            data-running={taskState(task) === "running"}
          >
            {taskState(task) === "running" ? "● Running" : "Saved history"}
          </span>
        </div>
        <div className={styles.sessionTotals}>
          <span>Task total ·</span>
          <div>
            <span>
              In <b>{usage ? compactNumber(usage.input_tokens) : "—"}</b>
            </span>
            <span>
              Cache{" "}
              <b>{usage ? compactNumber(usage.cache_read_tokens) : "—"}</b>
            </span>
            <span>
              Out <b>{usage ? compactNumber(usage.output_tokens) : "—"}</b>
            </span>
          </div>
        </div>
        <Tabs.List
          aria-label="Agent sessions"
          className={styles.channelList}
          loop
        >
          <div className={styles.agentSection}>
            <h3>
              <UserCircleIcon size={14} />
              <span>Main Agent</span>
              <TaskButton
                className={styles.newMainButton}
                onClick={() => void newMain()}
                disabled={creating}
              >
                <PlusIcon size={11} />
                {creating ? "Creating…" : "New"}
              </TaskButton>
            </h3>
            {mainSessions.map((conversation, index) => (
              <Tabs.Trigger
                key={conversation.id}
                value={"main:" + conversation.id}
                className={styles.agentChannel}
              >
                Main Agent · Session #{index + 1}
              </Tabs.Trigger>
            ))}
            {!mainSessions.length && (
              <span className={styles.noChannel}>
                {conversations.loading ? "Loading…" : "No conversation yet"}
              </span>
            )}
            {conversations.more && (
              <TaskButton
                className={styles.historyButton}
                onClick={conversations.loadMore}
              >
                Earlier sessions
              </TaskButton>
            )}
          </div>
          <div className={styles.agentSection}>
            <h3>
              <BrainIcon size={14} />
              <span>Planner</span>
            </h3>
            <Tabs.Trigger value="planner" className={styles.agentChannel}>
              Planner · Situation assessment
            </Tabs.Trigger>
          </div>
          <div className={styles.agentSection}>
            <h3>
              <ClockCounterClockwiseIcon size={14} />
              <span>System audit</span>
            </h3>
            <Tabs.Trigger value="audit" className={styles.agentChannel}>
              System events · Audit history
            </Tabs.Trigger>
          </div>
          <div className={styles.agentSection}>
            <h3>
              <RobotIcon size={14} />
              <span>Workers</span>
            </h3>
            {workers.data?.nodes.map((node) => (
              <Tabs.Trigger
                key={node.id}
                value={"worker:" + node.id}
                className={styles.agentChannel}
                title={taskNodeTitle(node)}
                aria-label={"Worker intent " + node.id}
              >
                <WorkerState state={node.state} />
                <small className={styles.intentBadge}>#{node.id}</small>
                <span>{taskNodeTitle(node)}</span>
              </Tabs.Trigger>
            ))}
            {!workers.data?.nodes.length && (
              <span className={styles.noChannel}>
                {workers.loading ? "Loading…" : "No worker intents yet"}
              </span>
            )}
            {workers.data?.has_more && (
              <TaskButton
                className={styles.historyButton}
                onClick={() => {
                  if (workers.data?.next_before_id)
                    setCursors((c) => [...c, workers.data!.next_before_id!]);
                }}
              >
                Earlier workers
              </TaskButton>
            )}
            {cursors.length > 1 && (
              <TaskButton
                className={styles.historyButton}
                onClick={() => setCursors((c) => c.slice(0, -1))}
              >
                Newer workers
              </TaskButton>
            )}
          </div>
        </Tabs.List>
        <TaskError
          message={
            error ?? conversations.error ?? workers.error ?? summary.error
          }
        />
      </aside>
      <div className={styles.sessionMain}>
        <Tabs.Content
          key={selected}
          value={selected}
          className={styles.sessionPanel}
          tabIndex={-1}
        >
          {mainId ? (
            <TaskChat
              id={id}
              embedded
              compact
              conversationId={mainId}
              title={mainTitle}
            />
          ) : selected === "audit" ? (
            <div className={styles.auditChannel}>
              <div className={styles.sessionLogHeader}>
                <strong>System events · Audit history</strong>
              </div>
              <TaskActivity id={id} />
            </div>
          ) : (
            <ChannelTranscript id={id} channel={channel} />
          )}
        </Tabs.Content>
      </div>
    </Tabs.Root>
  );
}
