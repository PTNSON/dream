"use client";

import { useRef, useState, type FormEvent } from "react";
import { Bot, User } from "lucide-react";
import { Button, Empty, ErrorText, JsonBlock, MarkdownView, Pager, StatusPill, Textarea } from "@/components/ui";
import { taskRequest, useTaskResource } from "@/lib/task-client";
import { dateTime, textContent, type ChatTurn, type PageInfo } from "@/lib/task-types";

/** One MainAgent conversation bound to this task. */
export function MainChat({ id, conversationId, title }: { id: string; conversationId: string; title: string }) {
  const [cursors, setCursors] = useState(["0"]);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lock = useRef(false);
  // Same text + conversation reuses its key so a retried send is not duplicated.
  const requestKey = useRef<{ message: string; conversation: string; key: string } | null>(null);
  const turns = useTaskResource<PageInfo & { turns: ChatTurn[] }>(
    `/${id}/chat/conversations/${conversationId}/messages?limit=50&after_id=${cursors.at(-1)}`,
  );
  const status = useTaskResource<{ running: boolean; turn: ChatTurn | null }>(`/${id}/chat/status`);

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = message.trim();
    if (lock.current || !text) return;
    lock.current = true;
    setPending(true);
    setError(null);
    if (requestKey.current?.message !== text || requestKey.current?.conversation !== conversationId)
      requestKey.current = { message: text, conversation: conversationId, key: crypto.randomUUID() };
    try {
      const accepted = await taskRequest<ChatTurn>(`/${id}/chat/messages`, {
        method: "POST",
        body: JSON.stringify({ conversation_id: conversationId, message: text, request_key: requestKey.current.key }),
      });
      setMessage("");
      requestKey.current = null;
      setCursors((c) => [...c, (BigInt(accepted.id) - 1n).toString()]);
      turns.reload();
      status.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not send message.");
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  async function stop() {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      await taskRequest(`/${id}/chat/stop`, { method: "POST", body: "{}" });
      status.reload();
      turns.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not stop reply.");
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  const rows = turns.data?.turns ?? [];
  return (
    <section className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
        <strong className="flex-1 text-sm">{title}</strong>
        <span className="text-xs text-muted-foreground">{status.data?.running ? "Processing a turn for this task" : "Task-bound conversation"}</span>
      </div>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto bg-muted/30 px-4 py-4">
        <ErrorText message={turns.error} />
        {rows.map((turn) => (
          <article key={turn.id} className="space-y-2">
            <div className="flex justify-end">
              <div className="max-w-[80%] rounded-lg bg-brand px-3 py-2 text-sm text-white">
                <div className="mb-0.5 flex items-center gap-1 text-[11px] opacity-80">
                  <User className="h-3 w-3" /> You · {dateTime(turn.created_at)}
                </div>
                <p className="whitespace-pre-wrap break-words">{turn.message}</p>
              </div>
            </div>
            <div className="max-w-[90%] rounded-lg border border-border bg-card px-3 py-2">
              <div className="mb-1 flex items-center gap-2 text-xs font-medium">
                <Bot className="h-3.5 w-3.5 text-violet-600" /> MainAgent <StatusPill value={turn.state} />
              </div>
              {textContent(turn.reply) ? (
                <MarkdownView value={textContent(turn.reply)} />
              ) : turn.reply ? (
                <JsonBlock value={turn.reply} />
              ) : (
                <p className="text-xs text-muted-foreground">{["queued", "running"].includes(turn.state) ? "Reply pending…" : "No reply recorded."}</p>
              )}
              {turn.error && <p className="mt-1 text-xs text-danger">{turn.error}</p>}
            </div>
          </article>
        ))}
        {!rows.length && (
          <Empty title={turns.loading ? "Loading conversation…" : "No messages on this page"}>Ask about this task, its progress or recorded findings.</Empty>
        )}
      </div>
      <Pager
        more={Boolean(turns.data?.has_more)}
        loading={turns.loading}
        canPrevious={cursors.length > 1}
        onPrevious={() => setCursors((c) => c.slice(0, -1))}
        onNext={() => turns.data?.next_after_id && setCursors((c) => [...c, turns.data!.next_after_id!])}
      />
      <form onSubmit={send} className="space-y-2 border-t border-border bg-card p-3">
        <Textarea
          aria-label="Message"
          rows={3}
          maxLength={64000}
          value={message}
          disabled={pending}
          onChange={(e) => setMessage(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void send(e);
          }}
          placeholder="Ask about the task or provide additional instructions… (Ctrl+Enter to send)"
        />
        <ErrorText message={error ?? status.error} />
        <div className="flex justify-end gap-2">
          {status.data?.running && (
            <Button onClick={() => void stop()} disabled={pending}>
              Stop reply
            </Button>
          )}
          <Button
            type="submit"
            variant="primary"
            loading={pending}
            disabled={!message.trim() || Boolean(status.data?.running) || Boolean(status.error)}
          >
            Send message
          </Button>
        </div>
      </form>
    </section>
  );
}
