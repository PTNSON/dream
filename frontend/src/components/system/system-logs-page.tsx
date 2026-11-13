"use client";

import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Terminal } from "lucide-react";
import { dateTime } from "@/lib/task-types";
import { Button, ErrorMessage, Input, Refresh, Sheet, Tag } from "./system-ui";
import { GovernanceEmpty, GovernanceHeading } from "./governance-ui";
import { humanizeKind, useSystemEvents, type SystemEvent } from "./system-feed";
import css from "./governance.module.css";
import styles from "./system.module.css";

type Level = "info" | "warn" | "error";

function levelOf(event: SystemEvent): Level {
  const state = [event.data.status, event.data.state, event.data.kind, event.data.level].map(String);
  if (state.some((value) => ["error", "failed", "tool_error", "model_error"].includes(value))) return "error";
  if (state.some((value) => ["warn", "warning", "timeout", "interrupted", "blocked", "exhausted"].includes(value))) return "warn";
  return "info";
}

export function SystemLogsPage() {
  const [paused, setPaused] = useState(false);
  const feed = useSystemEvents(paused);
  const [query, setQuery] = useState("");
  const [level, setLevel] = useState<"all" | Level>("all");
  const [task, setTask] = useState("");
  const [selected, setSelected] = useState<SystemEvent | null>(null);
  const consoleRef = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const priorHeight = useRef<number | null>(null);
  const rows = useMemo(() => feed.rows.map((event) => ({
    event, level: levelOf(event), summary: JSON.stringify(event.data),
  })), [feed.rows]);
  const counts = rows.reduce((result, row) => {
    result[row.level] += 1;
    return result;
  }, { info: 0, warn: 0, error: 0 });
  const search = query.trim().toLowerCase();
  const filtered = rows.filter((row) =>
    (level === "all" || row.level === level) && (!task || row.event.exploration_id === task)
    && (!search || (row.event.kind + " " + row.summary).toLowerCase().includes(search)));

  useLayoutEffect(() => {
    const el = consoleRef.current;
    if (!el) return;
    if (priorHeight.current !== null && !feed.loading) {
      el.scrollTop += el.scrollHeight - priorHeight.current;
      priorHeight.current = null;
    } else if (follow.current && !paused) {
      el.scrollTop = el.scrollHeight;
    }
  }, [rows, paused, filtered.length, feed.loading]);

  return <div className={css.page}>
    <GovernanceHeading icon={<Terminal size={20} />} title="System logs"
      description="Follow Dream’s persisted audit events for tasks, tools and graph changes." />
    <div className={css.toolbar}>
      <div className={css.filters}>
        <Input aria-label="Search logs" value={query} onChange={(event) => setQuery(event.target.value)}
          placeholder="Search logs…" />
        <Input aria-label="Filter by task ID" value={task}
          onChange={(event) => setTask(event.target.value.replace(/\D/g, ""))}
          placeholder="Task #" style={{ width: 100 }} />
        <div className={css.actions} role="group" aria-label="Log level">
          {(["all", "info", "warn", "error"] as const).map((value) => <Button key={value}
            variant={value === level ? "primary" : "secondary"} aria-pressed={value === level}
            onClick={() => setLevel(value)}>{value === "all" ? "All" : value}</Button>)}
        </div>
        <Button variant={paused ? "primary" : "secondary"} onClick={() => setPaused(!paused)}>
          {paused ? "Resume" : "Pause"}
        </Button>
        <Button onClick={feed.clear}>Clear view</Button>
        <Refresh busy={feed.loading} onClick={() => void feed.refresh()} />
      </div>
      <p>{rows.length} lines · {counts.warn} warnings · {counts.error} errors</p>
    </div>
    <ErrorMessage message={feed.error} />
    <div className={css.panel + " " + css.console} tabIndex={0} aria-label="System log console" ref={consoleRef}
      onScroll={(event) => {
        const el = event.currentTarget;
        follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
      }}>
      {feed.older && <div className="flex justify-center py-2">
        <Button disabled={feed.loading} onClick={() => {
          priorHeight.current = consoleRef.current?.scrollHeight ?? null;
          void feed.loadOlder();
        }}>Load older</Button>
      </div>}
      {!filtered.length && <GovernanceEmpty icon={<Terminal />}
        title={feed.loading ? "Loading audit events…" : feed.error ? "System logs unavailable" : "No matching log lines"} />}
      {filtered.map(({ event, level, summary }) => <div className={css.line} key={event.id} data-level={level}>
        <span className={css.dot} title={level} aria-label={level} />
        <time dateTime={event.created_at}>{dateTime(event.created_at)}</time>
        <code>{event.kind}</code>
        <button type="button" onClick={() => setSelected(event)}>
          {event.exploration_id ? "task #" + event.exploration_id + " · " : ""}{summary}
        </button>
      </div>)}
    </div>
    <Sheet open={selected !== null} onClose={() => setSelected(null)} title={selected ? humanizeKind(selected.kind) : "Log details"}
      description="Original event from the audit stream.">
      {selected && <div className={styles.editorBody}>
        <div className={css.inline}><Tag>{selected.kind}</Tag><span>{dateTime(selected.created_at)}</span></div>
        <div className={css.detail}><h3>Event data</h3><pre>{JSON.stringify(selected.data, null, 2)}</pre></div>
      </div>}
    </Sheet>
  </div>;
}
