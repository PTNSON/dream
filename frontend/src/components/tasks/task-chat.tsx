"use client";
import { useEffect, useRef, useState } from "react";
import { taskRequest, useTaskPages, useTaskResource } from "@/lib/task-client";
import {
  dateTime,
  textContent,
  type Conversation,
  type ChatTurn,
  type PageInfo,
} from "@/lib/task-types";
import { Card } from "../ui/card";
import { RecordedJSON, TaskMarkdown } from "./task-panels";
import {
  TaskButton,
  TaskEmpty,
  TaskError,
  TaskPager,
  TaskStatus,
} from "./task-ui";
import styles from "./tasks.module.css";
import { DashboardSelect } from "../ui/dashboard-controls";

export function TaskChat({
  id,
  embedded = false,
  conversationId,
  compact = false,
  title,
}: {
  id: string;
  embedded?: boolean;
  conversationId?: string;
  compact?: boolean;
  title?: string;
}) {
  const conversations = useTaskPages<Conversation>(
    conversationId ? null : `/${id}/chat/conversations?limit=100`,
    "conversations",
  );
  const [localSelected, setSelected] = useState<string | null>(null);
  const selected = conversationId ?? localSelected;
  const [cursors, setCursors] = useState(["0"]);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lock = useRef(false);
  const requestKey = useRef<{
    message: string;
    conversation: string;
    key: string;
  } | null>(null);
  useEffect(() => {
    if (!selected && conversations.rows.length)
      setSelected(String(conversations.rows[0].id));
  }, [selected, conversations.rows]);
  const turns = useTaskResource<PageInfo & { turns: ChatTurn[] }>(
    selected
      ? `/${id}/chat/conversations/${selected}/messages?limit=50&after_id=${cursors[cursors.length - 1]}`
      : null,
  );
  const status = useTaskResource<{ running: boolean; turn: ChatTurn | null }>(
    `/${id}/chat/status`,
  );
  async function newChat() {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      const result = await taskRequest<Conversation>(
        `/${id}/chat/conversations`,
        { method: "POST", body: JSON.stringify({ title: "MainAgent" }) },
      );
      setSelected(String(result.id));
      setCursors(["0"]);
      conversations.loadMore();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not create conversation.",
      );
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (lock.current || !selected || !message.trim()) return;
    lock.current = true;
    setPending(true);
    setError(null);
    const text = message.trim();
    if (
      requestKey.current?.message !== text ||
      requestKey.current?.conversation !== selected
    )
      requestKey.current = {
        message: text,
        conversation: selected,
        key: crypto.randomUUID(),
      };
    try {
      const accepted = await taskRequest<ChatTurn>(`/${id}/chat/messages`, {
        method: "POST",
        body: JSON.stringify({
          conversation_id: selected,
          message: text,
          request_key: requestKey.current.key,
        }),
      });
      setMessage("");
      requestKey.current = null;
      setCursors((values) => [
        ...values,
        (BigInt(accepted.id) - 1n).toString(),
      ]);
      turns.reload();
      status.reload();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Could not send message.",
      );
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
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Could not stop reply.",
      );
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  return (
    <div className={embedded ? styles.stack : styles.chat}>
      {compact ? null : embedded ? (
        <div className={styles.toolbar}>
          <div>
            <strong>MainAgent conversation</strong>
            {conversations.rows.length > 0 && (
              <DashboardSelect
                label="Conversation"
                value={selected ?? ""}
                onValueChange={(v) => {
                  setSelected(v);
                  setCursors(["0"]);
                }}
                options={conversations.rows.map((c) => ({
                  value: String(c.id),
                  label: `${c.title} · #${c.id}`,
                }))}
              />
            )}
          </div>
          <TaskButton onClick={() => void newChat()} disabled={pending}>
            New conversation
          </TaskButton>
          {conversations.more && (
            <TaskButton
              onClick={conversations.loadMore}
              disabled={conversations.loading}
            >
              More conversations
            </TaskButton>
          )}
          <TaskError message={conversations.error} />
        </div>
      ) : (
        <aside className={styles.chatSidebar} aria-label="Task conversations">
          <TaskButton onClick={() => void newChat()} disabled={pending}>
            New conversation
          </TaskButton>
          {conversations.rows.map((conversation) => (
            <TaskButton
              key={String(conversation.id)}
              variant={
                String(conversation.id) === selected ? "primary" : "secondary"
              }
              onClick={() => {
                setSelected(String(conversation.id));
                setCursors(["0"]);
              }}
            >
              {conversation.title} · #{String(conversation.id)}
            </TaskButton>
          ))}
          {conversations.more && (
            <TaskButton
              onClick={conversations.loadMore}
              disabled={conversations.loading}
            >
              More conversations
            </TaskButton>
          )}
          <TaskError message={conversations.error} />
        </aside>
      )}
      <Card className={styles.card}>
        <div className={styles.toolbar}>
          <strong>{title ?? "MainAgent"}</strong>
          <span className={styles.muted}>
            {status.data?.running
              ? "Processing a turn for this task"
              : "Task-bound conversation"}
          </span>
        </div>
        <div className={styles.chatMessages}>
          <TaskError message={turns.error} />
          {turns.data?.turns.map((turn) => (
            <article className={styles.chatTurn} key={turn.id}>
              <strong>
                You{" "}
                <span className={styles.muted}>
                  · {dateTime(turn.created_at)}
                </span>
              </strong>
              <p>{turn.message}</p>
              <strong>
                MainAgent <TaskStatus value={turn.state} />
              </strong>
              {textContent(turn.reply) ? (
                <TaskMarkdown value={textContent(turn.reply)} />
              ) : turn.reply ? (
                <RecordedJSON value={turn.reply} />
              ) : (
                <p className={styles.help}>
                  {["queued", "running"].includes(turn.state)
                    ? "Reply pending…"
                    : "No reply recorded."}
                </p>
              )}
              {turn.error && <p className={styles.inlineError}>{turn.error}</p>}
            </article>
          ))}
          {!turns.data?.turns.length && (
            <TaskEmpty
              title={
                conversations.loading || turns.loading
                  ? "Loading conversation…"
                  : selected
                    ? "No messages on this page"
                    : "Start a conversation"
              }
            >
              {selected
                ? "Ask about this task, its progress or recorded findings."
                : "Create a conversation to review this task with MainAgent."}
            </TaskEmpty>
          )}
        </div>
        {selected && (
          <TaskPager
            more={Boolean(turns.data?.has_more)}
            loading={turns.loading}
            canPrevious={cursors.length > 1}
            onPrevious={() => setCursors((c) => c.slice(0, -1))}
            onNext={() => {
              if (turns.data?.next_after_id)
                setCursors((c) => [...c, turns.data!.next_after_id!]);
            }}
          />
        )}
        <form className={styles.chatCompose} onSubmit={send}>
          <label className={styles.fieldLabel} htmlFor="task-chat-message">
            Message
          </label>
          <textarea
            id="task-chat-message"
            className={styles.textarea}
            rows={3}
            maxLength={64000}
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            placeholder="Ask about the task or provide additional instructions…"
            disabled={!selected || pending}
          />
          <TaskError message={error} />
          <TaskError message={status.error} />
          <div className={styles.actions}>
            {status.data?.running && (
              <TaskButton onClick={() => void stop()} disabled={pending}>
                Stop reply
              </TaskButton>
            )}
            <TaskButton
              type="submit"
              variant="primary"
              disabled={
                !selected ||
                !message.trim() ||
                pending ||
                Boolean(status.data?.running) ||
                Boolean(status.error)
              }
            >
              {pending ? "Sending…" : "Send message"}
            </TaskButton>
          </div>
        </form>
      </Card>
    </div>
  );
}
