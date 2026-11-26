"use client";

import { useRef, useState, type ReactNode } from "react";
import { AlertCircle, Brain, CheckCircle2, History, Loader2, Plus, Bot, UserCircle } from "lucide-react";
import { Button, Card, ErrorText } from "@/components/ui";
import { taskRequest, useTaskPages, useTaskResource } from "@/lib/task-client";
import { compactNumber, taskNodeTitle, taskState, type Conversation, type Node, type PageInfo, type Task } from "@/lib/task-types";
import { cn } from "@/lib/utils";
import { Transcript, type Channel } from "./transcript";
import { MainChat } from "./main-chat";
import { AuditLog } from "./audit-log";

function WorkerState({ state }: { state: string }) {
  if (state === "done" || state === "completed") return <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />;
  if (["interrupted", "exhausted", "failed", "error", "blocked"].includes(state)) return <AlertCircle className="h-3.5 w-3.5 shrink-0 text-amber-600" />;
  if (state === "running") return <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-blue-600" />;
  return <span className="mx-[3px] h-2 w-2 shrink-0 rounded-full border border-slate-400" />;
}

function Group({ icon, title, action, children }: { icon: ReactNode; title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <div className="py-2">
      <div className="flex items-center gap-1.5 px-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        {icon}
        <span className="flex-1">{title}</span>
        {action}
      </div>
      <div className="space-y-0.5 px-1.5">{children}</div>
    </div>
  );
}

function ChannelButton({ active, onClick, children, title }: { active: boolean; onClick: () => void; children: ReactNode; title?: string }) {
  return (
    <button
      role="tab"
      aria-selected={active}
      title={title}
      onClick={onClick}
      className={cn(
        "flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] transition-colors",
        active ? "bg-brand-subtle font-medium text-brand" : "text-foreground/80 hover:bg-accent",
      )}
    >
      {children}
    </button>
  );
}

/**
 * Session view: pick a channel on the left (MainAgent conversation, planner,
 * system audit, or one worker per intent) and follow its live transcript.
 */
export function SessionWorkspace({ id, task }: { id: string; task: Task }) {
  const [selected, setSelected] = useState("planner");
  const [cursors, setCursors] = useState(["0"]);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<Conversation | null>(null);
  const lock = useRef(false);

  const conversations = useTaskPages<Conversation>(`/${id}/chat/conversations?limit=100`, "conversations");
  const mainSessions = [...new Map([...conversations.rows, ...(created ? [created] : [])].map((c) => [String(c.id), c])).values()].sort(
    (a, b) => (BigInt(a.id) < BigInt(b.id) ? -1 : 1),
  );
  const workerQuery = new URLSearchParams({ kind: "intent", limit: "100" });
  if (cursors.at(-1) === "0") workerQuery.set("latest", "true");
  else workerQuery.set("before_id", cursors.at(-1)!);
  const workers = useTaskResource<PageInfo & { nodes: Node[]; next_before_id?: string | null }>(`/${id}/nodes?${workerQuery}`);
  const summary = useTaskResource<Task>(`/${id}/summary`);
  const workerId = selected.startsWith("worker:") ? selected.slice(7) : null;
  const worker = useTaskResource<Node>(workerId ? `/${id}/nodes/${workerId}` : null);
  const mainId = selected.startsWith("main:") ? selected.slice(5) : undefined;
  const mainIndex = mainSessions.findIndex((c) => String(c.id) === mainId);
  const usage = summary.data?.usage;
  const running = taskState(task) === "running";

  async function newMain() {
    if (lock.current) return;
    lock.current = true;
    setCreating(true);
    setError(null);
    try {
      const result = await taskRequest<Conversation>(`/${id}/chat/conversations`, { method: "POST", body: JSON.stringify({ title: "MainAgent" }) });
      setCreated({ ...result, id: String(result.id) });
      setSelected(`main:${result.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not create conversation.");
    } finally {
      conversations.reload();
      lock.current = false;
      setCreating(false);
    }
  }

  const channel: Channel = workerId
    ? { key: selected, agent: "worker", nodeId: workerId, title: `Worker #${workerId}${worker.data ? ` · ${taskNodeTitle(worker.data)}` : ""}` }
    : { key: "planner", agent: "planner", title: "Planner · Situation assessment" };

  return (
    <div className="flex min-h-0 flex-1 gap-3">
      <Card className="flex w-72 shrink-0 flex-col overflow-hidden">
        <div className="border-b border-border px-3 py-2.5">
          <div className="flex items-center justify-between">
            <span className="text-sm font-semibold">Sessions</span>
            <span className={cn("text-[11px]", running ? "font-medium text-blue-600" : "text-muted-foreground")}>
              {running ? "● Running" : "Saved history"}
            </span>
          </div>
          <div className="mt-1.5 grid grid-cols-3 gap-1 text-center text-[11px] text-muted-foreground">
            {(
              [
                ["In", usage?.input_tokens],
                ["Cache", usage?.cache_read_tokens],
                ["Out", usage?.output_tokens],
              ] as const
            ).map(([label, value]) => (
              <div key={label} className="rounded bg-muted px-1 py-1">
                {label} <b className="text-foreground">{value !== undefined ? compactNumber(value) : "—"}</b>
              </div>
            ))}
          </div>
          <p className="mt-1 text-[10px] text-muted-foreground">Task total token usage</p>
        </div>

        <div role="tablist" aria-label="Agent sessions" aria-orientation="vertical" className="min-h-0 flex-1 divide-y divide-border overflow-y-auto">
          <Group
            icon={<UserCircle className="h-3.5 w-3.5" />}
            title="Main Agent"
            action={
              <Button size="xs" className="h-6 px-1.5 text-[11px]" loading={creating} onClick={() => void newMain()}>
                {!creating && <Plus className="h-3 w-3" />} New
              </Button>
            }
          >
            {mainSessions.map((c, index) => (
              <ChannelButton key={String(c.id)} active={selected === `main:${c.id}`} onClick={() => setSelected(`main:${c.id}`)}>
                Main Agent · Session #{index + 1}
              </ChannelButton>
            ))}
            {!mainSessions.length && <p className="px-2 py-1 text-xs text-muted-foreground">{conversations.loading ? "Loading…" : "No conversation yet"}</p>}
            {conversations.more && (
              <Button size="xs" variant="ghost" className="w-full" onClick={conversations.loadMore}>
                Earlier sessions
              </Button>
            )}
          </Group>

          <Group icon={<Brain className="h-3.5 w-3.5" />} title="Planner">
            <ChannelButton active={selected === "planner"} onClick={() => setSelected("planner")}>
              Planner · Situation assessment
            </ChannelButton>
          </Group>

          <Group icon={<History className="h-3.5 w-3.5" />} title="System audit">
            <ChannelButton active={selected === "audit"} onClick={() => setSelected("audit")}>
              System events · Audit history
            </ChannelButton>
          </Group>

          <Group icon={<Bot className="h-3.5 w-3.5" />} title={`Workers${workers.data ? ` · ${workers.data.nodes.length}` : ""}`}>
            {workers.data?.nodes.map((node) => (
              <ChannelButton
                key={node.id}
                active={selected === `worker:${node.id}`}
                onClick={() => setSelected(`worker:${node.id}`)}
                title={taskNodeTitle(node)}
              >
                <WorkerState state={node.state} />
                <span className="shrink-0 font-mono text-[11px] text-muted-foreground">#{node.id}</span>
                <span className="truncate">{taskNodeTitle(node)}</span>
              </ChannelButton>
            ))}
            {!workers.data?.nodes.length && (
              <p className="px-2 py-1 text-xs text-muted-foreground">{workers.loading || !workers.data ? "Loading…" : "No worker intents yet"}</p>
            )}
            <div className="flex gap-1 pt-1">
              {workers.data?.has_more && (
                <Button
                  size="xs"
                  variant="ghost"
                  className="flex-1"
                  onClick={() => workers.data?.next_before_id && setCursors((c) => [...c, workers.data!.next_before_id!])}
                >
                  Earlier workers
                </Button>
              )}
              {cursors.length > 1 && (
                <Button size="xs" variant="ghost" className="flex-1" onClick={() => setCursors((c) => c.slice(0, -1))}>
                  Newer workers
                </Button>
              )}
            </div>
          </Group>
        </div>
        <div className="space-y-1 p-2 empty:hidden">
          {(error ?? conversations.error ?? workers.error ?? summary.error) && (
            <ErrorText message={error ?? conversations.error ?? workers.error ?? summary.error} />
          )}
        </div>
      </Card>

      <Card key={selected} className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {mainId ? (
          <MainChat id={id} conversationId={mainId} title={mainIndex >= 0 ? `Main Agent · Session #${mainIndex + 1}` : "Main Agent"} />
        ) : selected === "audit" ? (
          <AuditLog id={id} />
        ) : (
          <Transcript id={id} channel={channel} />
        )}
      </Card>
    </div>
  );
}
