"use client";

import {
  useRef,
  useState,
  type ReactNode,
  type InputHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import * as AlertDialog from "@radix-ui/react-alert-dialog";
import * as Tabs from "@radix-ui/react-tabs";
import * as Switch from "@radix-ui/react-switch";
import * as Accordion from "@radix-ui/react-accordion";
import { CaretDownIcon } from "@phosphor-icons/react/dist/csr/CaretDown";
import { XIcon } from "@phosphor-icons/react/dist/csr/X";
import { ArrowClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowClockwise";
import { CaretUpDownIcon } from "@phosphor-icons/react/dist/csr/CaretUpDown";
import { TaskButton, TaskCheckbox } from "../tasks/task-ui";
import { DashboardSelect } from "../ui/dashboard-controls";
import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  getPaginationRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from "@tanstack/react-table";
import tableStyles from "../tasks/tasks.module.css";
import type { Schema } from "@/lib/system-types";
import styles from "./system.module.css";

export {
  TaskButton as Button,
  TaskCheckbox as Check,
  DashboardSelect as Select,
};
export function PageHeading({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children?: ReactNode;
}) {
  return (
    <header className={styles.pageHeading}>
      <div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      <div className={styles.actions}>{children}</div>
    </header>
  );
}
export function Refresh({
  onClick,
  busy,
}: {
  onClick: () => void;
  busy: boolean;
}) {
  return (
    <TaskButton onClick={onClick} disabled={busy}>
      <ArrowClockwiseIcon size={15} className={busy ? styles.spinning : ""} />
      Refresh
    </TaskButton>
  );
}
export type TagTone = "neutral" | "blue" | "green" | "amber" | "violet" | "red";
export function Tag({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: TagTone;
}) {
  return (
    <span className={styles.tag} data-tone={tone}>
      {children}
    </span>
  );
}
export function Status({ enabled }: { enabled: boolean }) {
  return (
    <span className={styles.status} data-enabled={enabled}>
      <i />
      {enabled ? "Enabled" : "Disabled"}
    </span>
  );
}
export function Toggle({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <Switch.Root
      className={styles.switch}
      checked={checked}
      onCheckedChange={onChange}
      aria-label={label}
      disabled={disabled}
    >
      <Switch.Thumb className={styles.switchThumb} />
    </Switch.Root>
  );
}
export function ToggleRow({
  checked,
  onChange,
  label,
  description,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  description?: string;
}) {
  return (
    <div className={styles.toggleRow}>
      <div>
        <strong>{label}</strong>
        {description && <p>{description}</p>}
      </div>
      <Toggle checked={checked} onChange={onChange} label={label} />
    </div>
  );
}
export function ErrorMessage({ message }: { message: string | null }) {
  return message ? (
    <p className={styles.error} role="alert">
      {message}
    </p>
  ) : null;
}
export function Notice({ children }: { children: ReactNode }) {
  return <div className={styles.notice}>{children}</div>;
}
export function Empty({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className={styles.empty}>
      <strong>{title}</strong>
      {children && <p>{children}</p>}
    </div>
  );
}
export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className={styles.field}>
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}
export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input {...props} className={`${styles.input} ${props.className ?? ""}`} />
  );
}
export function Textarea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      {...props}
      className={`${styles.input} ${styles.textarea} ${props.className ?? ""}`}
    />
  );
}
export function FormFooter({
  pending,
  label = "Save changes",
  onCancel,
  children,
}: {
  pending: boolean;
  label?: string;
  onCancel?: () => void;
  children?: ReactNode;
}) {
  return (
    <footer className={styles.formFooter}>
      {children}
      <span className={styles.grow} />
      {onCancel && (
        <TaskButton onClick={onCancel} disabled={pending}>
          Cancel
        </TaskButton>
      )}
      <TaskButton type="submit" variant="primary" disabled={pending}>
        {pending ? "Saving…" : label}
      </TaskButton>
    </footer>
  );
}
export function Sheet({
  open,
  onClose,
  title,
  description,
  wide,
  compact,
  pending = false,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description: string;
  wide?: boolean;
  compact?: boolean;
  pending?: boolean;
  children: ReactNode;
}) {
  const returnFocus = useRef<HTMLElement | null>(null);
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(value) => {
        if (!value && !pending) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className={styles.overlay} />
        <Dialog.Content
          className={styles.sheet}
          data-wide={wide}
          data-compact={compact}
          onOpenAutoFocus={() => {
            returnFocus.current = document.activeElement as HTMLElement;
          }}
          onCloseAutoFocus={(event) => {
            if (returnFocus.current?.isConnected) {
              event.preventDefault();
              returnFocus.current.focus();
            }
          }}
        >
          <header className={styles.sheetHeader}>
            <div>
              <Dialog.Title>{title}</Dialog.Title>
              <Dialog.Description>{description}</Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button
                className={styles.iconButton}
                disabled={pending}
                aria-label="Close editor"
              >
                <XIcon size={19} />
              </button>
            </Dialog.Close>
          </header>
          <div className={styles.sheetContents}>{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
export function Confirm({
  open,
  onClose,
  title,
  description,
  pending,
  onConfirm,
  action = "Delete",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description: string;
  pending: boolean;
  onConfirm: () => void;
  action?: string;
}) {
  return (
    <AlertDialog.Root
      open={open}
      onOpenChange={(v) => {
        if (!v && !pending) onClose();
      }}
    >
      <AlertDialog.Portal>
        <AlertDialog.Overlay className={styles.overlay} />
        <AlertDialog.Content className={styles.confirm}>
          <AlertDialog.Title>{title}</AlertDialog.Title>
          <AlertDialog.Description>{description}</AlertDialog.Description>
          <div className={styles.actions}>
            <AlertDialog.Cancel asChild>
              <TaskButton disabled={pending}>Cancel</TaskButton>
            </AlertDialog.Cancel>
            <TaskButton variant="danger" onClick={onConfirm} disabled={pending}>
              {pending ? "Working…" : action}
            </TaskButton>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
export function EditorTabs({
  tabs,
  value,
  onChange,
  label = "Configuration sections",
}: {
  tabs: { key: string; label: ReactNode; content: ReactNode }[];
  value: string;
  onChange: (v: string) => void;
  label?: string;
}) {
  return (
    <Tabs.Root
      className={styles.editorTabs}
      value={value}
      onValueChange={onChange}
    >
      <Tabs.List className={styles.tabList} aria-label={label}>
        {tabs.map((t) => (
          <Tabs.Trigger className={styles.tab} key={t.key} value={t.key}>
            {t.label}
          </Tabs.Trigger>
        ))}
      </Tabs.List>
      {tabs.map((t) => (
        <Tabs.Content
          forceMount
          className={styles.tabContent}
          value={t.key}
          key={t.key}
        >
          {t.content}
        </Tabs.Content>
      ))}
    </Tabs.Root>
  );
}
export function Disclosure({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <Accordion.Root type="single" collapsible className={styles.disclosure}>
      <Accordion.Item value="details">
        <Accordion.Header>
          <Accordion.Trigger>
            {title}
            <CaretDownIcon size={14} />
          </Accordion.Trigger>
        </Accordion.Header>
        <Accordion.Content>{children}</Accordion.Content>
      </Accordion.Item>
    </Accordion.Root>
  );
}
export function DataTable<T>({
  rows,
  columns,
  label,
  serverPage = false,
}: {
  rows: T[];
  columns: ColumnDef<T>[];
  label: string;
  serverPage?: boolean;
}) {
  const [pagination, setPagination] = useState({ pageIndex: 0, pageSize: 20 }),
    [sorting, setSorting] = useState<SortingState>([]);
  const table = useReactTable({
    data: rows,
    columns,
    manualPagination: serverPage,
    manualSorting: serverPage,
    enableSorting: !serverPage,
    state: { pagination, sorting },
    onPaginationChange: setPagination,
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
  });
  return (
    <div className={styles.tableFrame}>
      <div className={tableStyles.tableScroll} tabIndex={0} aria-label={label}>
        <table className={tableStyles.table}>
          <thead>
            {table.getHeaderGroups().map((g) => (
              <tr key={g.id}>
                {g.headers.map((h) => (
                  <th
                    key={h.id}
                    aria-sort={
                      h.column.getIsSorted() === "asc"
                        ? "ascending"
                        : h.column.getIsSorted() === "desc"
                          ? "descending"
                          : undefined
                    }
                  >
                    {h.column.getCanSort() ? (
                      <button onClick={h.column.getToggleSortingHandler()}>
                        {flexRender(h.column.columnDef.header, h.getContext())}
                        <CaretUpDownIcon size={12} />
                      </button>
                    ) : (
                      flexRender(h.column.columnDef.header, h.getContext())
                    )}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((r) => (
              <tr key={r.id}>
                {r.getVisibleCells().map((c) => (
                  <td key={c.id}>
                    {flexRender(c.column.columnDef.cell, c.getContext())}
                  </td>
                ))}
              </tr>
            ))}
            {!rows.length && (
              <tr>
                <td colSpan={columns.length}>No matching records.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {!serverPage && <footer className={styles.tableFooter}>
        <span>
          {rows.length
            ? `${pagination.pageIndex * pagination.pageSize + 1}–${Math.min((pagination.pageIndex + 1) * pagination.pageSize, rows.length)} of ${rows.length}`
            : "0"}{" "}
          records
        </span>
        <div className={styles.actions}>
          <DashboardSelect
            label="Rows per page"
            value={String(pagination.pageSize)}
            options={[20, 50, 100].map((n) => ({
              value: String(n),
              label: `${n} / page`,
            }))}
            onValueChange={(v) => table.setPageSize(Number(v))}
          />
          <TaskButton
            disabled={!table.getCanPreviousPage()}
            onClick={() => table.previousPage()}
          >
            Previous
          </TaskButton>
          <TaskButton
            disabled={!table.getCanNextPage()}
            onClick={() => table.nextPage()}
          >
            Next
          </TaskButton>
        </div>
      </footer>}
    </div>
  );
}
export function SchemaView({ schema }: { schema: Schema }) {
  const required = new Set(schema.required ?? []);
  const rows = Object.entries(schema.properties ?? {}).map(([name, p]) => ({
    name,
    type:
      p.type ??
      p.anyOf?.map((x) => x.type ?? "null").join(" | ") ??
      (p.$ref ? "reference" : "value"),
    required: required.has(name),
    description: p.description ?? "",
    default: p.default,
  }));
  return (
    <div className={styles.schema}>
      <h3>Parameters</h3>
      {rows.length ? (
        <DataTable
          rows={rows}
          label="Tool parameters"
          columns={[
            {
              accessorKey: "name",
              header: "Parameter",
              cell: ({ row }) => <code>{row.original.name}</code>,
            },
            {
              accessorKey: "type",
              header: "Type",
              cell: ({ row }) => <Tag>{row.original.type}</Tag>,
            },
            {
              accessorKey: "required",
              header: "Required",
              cell: ({ row }) => (row.original.required ? "Yes" : "No"),
            },
            { accessorKey: "description", header: "Description" },
          ]}
        />
      ) : (
        <Notice>This tool does not require parameters.</Notice>
      )}
      <Disclosure title="JSON schema">
        <pre className={styles.code}>{JSON.stringify(schema, null, 2)}</pre>
      </Disclosure>
    </div>
  );
}
