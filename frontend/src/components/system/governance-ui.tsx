"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import * as Tabs from "@radix-ui/react-tabs";
import { toast } from "sonner";
import { systemRequest } from "@/lib/system-client";
import { Button, Refresh } from "./system-ui";
import css from "./governance.module.css";

export function GovernanceTabs({ label, tabs, onChange }: {
  label: string; tabs: { key: string; label: string; content: ReactNode }[];
  onChange?: (key: string) => void;
}) {
  return <Tabs.Root defaultValue={tabs[0].key} onValueChange={onChange} className={css.tabs}>
    <Tabs.List aria-label={label} className={css.tabsList}>
      {tabs.map((tab) => <Tabs.Trigger key={tab.key} value={tab.key}>{tab.label}</Tabs.Trigger>)}
    </Tabs.List>
    {tabs.map((tab) => <Tabs.Content key={tab.key} value={tab.key} className={css.tabPanel}>
      {tab.content}
    </Tabs.Content>)}
  </Tabs.Root>;
}

export function GovernanceHeading({ title, description, icon, children }: {
  title: string; description: string; icon?: ReactNode; children?: ReactNode;
}) {
  return <header className={css.heading}>
    <div className={css.headingCopy}>
      {icon}
      <div><h1>{title}</h1><p>{description}</p></div>
    </div>
    {children && <div className={css.actions}>{children}</div>}
  </header>;
}

export function GovernanceEmpty({ icon, title, children }: {
  icon: ReactNode; title: string; children?: ReactNode;
}) {
  return <div className={css.empty}>
    {icon}<p>{title}</p>{children}
  </div>;
}

export function GovernanceTable({ label, headers, children, className = "" }: {
  label: string; headers: (string | { label: string; content: ReactNode })[]; children: ReactNode;
  className?: string;
}) {
  return <div className={`${css.tableScroll} ${className}`.trim()} tabIndex={0} role="region" aria-label={label}>
    <table className={css.table}>
      <thead><tr>{headers.map((header) => typeof header === "string"
        ? <th key={header} scope="col">{header}</th>
        : <th key={header.label} scope="col" aria-label={header.label}>{header.content}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}

export function RuleToolbar({ help, loading, onRefresh, onAdd }: {
  help: string; loading: boolean; onRefresh: () => void; onAdd: () => void;
}) {
  return <div className={css.toolbar}>
    <p>{help}</p>
    <div className={css.actions}>
      <Refresh busy={loading} onClick={onRefresh} />
      <Button variant="primary" disabled={loading} onClick={onAdd}><Plus size={14} /> Add rule</Button>
    </div>
  </div>;
}

export function RuleActions({ name, busy, onEdit, onDelete }: {
  name: string; busy: boolean; onEdit: () => void; onDelete: () => void;
}) {
  return <div className={css.rowActions}>
    <button type="button" className={css.iconButton} aria-label={`Edit ${name}`} title="Edit"
      disabled={busy} onClick={onEdit}><Pencil size={14} /></button>
    <button type="button" className={css.dangerIcon} aria-label={`Delete ${name}`} title="Delete"
      disabled={busy} onClick={onDelete}><Trash2 size={14} /></button>
  </div>;
}

export function usePolicyRules<T extends { id: string }>(path: string) {
  const [rows, setRows] = useState<T[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setRows(await systemRequest<T[]>(path));
      setError(null);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setLoading(false);
    }
  }, [path]);

  useEffect(() => { void reload(); }, [reload]);

  async function mutate(method: "POST" | "PUT" | "PATCH" | "DELETE", id?: string, body?: unknown, after?: () => void) {
    setBusy(true);
    try {
      await systemRequest(id ? `${path}/${id}` : path, {
        method,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      after?.();
      await reload();
    } catch (error) {
      toast.error((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return { rows, loading, busy, error, reload, mutate };
}

export function useCursorPage<T>(path: string, query = "", limit = 20, revision = 0) {
  const [cursors, setCursors] = useState<string[]>([]);
  const [page, setPage] = useState<{ items: T[]; next_before_id: string | null } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const before = cursors.at(-1);
  useEffect(() => {
    const request = new AbortController();
    setLoading(true);
    systemRequest<NonNullable<typeof page>>(
      `${path}?limit=${limit}${before ? "&before_id=" + before : ""}${query}`,
      { signal: request.signal },
    ).then((result) => {
      if (!request.signal.aborted) {
        setPage(result);
        setError(null);
      }
    }).catch((error: Error) => {
      if (!request.signal.aborted) setError(error.message);
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [path, query, limit, before, refresh, revision]);
  const next = page?.next_before_id;
  return {
    rows: page?.items ?? [], error, loading, pageNumber: cursors.length + 1,
    reload: () => setRefresh((value) => value + 1),
    next: next ? () => setCursors((values) => [...values, next]) : undefined,
    previous: before ? () => setCursors((values) => values.slice(0, -1)) : undefined,
  };
}

export function CursorPager({ loading, pageNumber, previous, next, children }: {
  loading: boolean; pageNumber: number; previous?: () => void; next?: () => void; children?: ReactNode;
}) {
  return <div className={css.pager}>
    <span>Page {pageNumber}</span>
    <div className={css.actions}>
      {children}
      <Button onClick={previous} disabled={!previous || loading}>Previous</Button>
      <Button onClick={next} disabled={!next || loading}>Next</Button>
    </div>
  </div>;
}
