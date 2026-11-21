"use client";

import {
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import * as AlertDialog from "@radix-ui/react-alert-dialog";
import * as Tabs from "@radix-ui/react-tabs";
import * as Checkbox from "@radix-ui/react-checkbox";
import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from "@tanstack/react-table";
import { XIcon } from "@phosphor-icons/react/dist/csr/X";
import { CheckIcon } from "@phosphor-icons/react/dist/csr/Check";
import { CaretUpDownIcon } from "@phosphor-icons/react/dist/csr/CaretUpDown";
import { DashboardButton } from "../ui/dashboard-controls";
import { TabsList, TabsTrigger } from "../ui/tabs";
import { statusLabels } from "@/lib/task-types";
import styles from "./tasks.module.css";

export function TaskButton({
  variant = "secondary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger";
}) {
  return (
    <DashboardButton
      className={`${styles.button} ${styles[variant]} ${className}`}
      {...props}
    />
  );
}
export function TaskStatus({ value }: { value: string }) {
  return (
    <span className={styles.status} data-state={value}>
      <i />
      {statusLabels[value] ?? value}
    </span>
  );
}
export function TaskError({ message }: { message: string | null }) {
  return message ? (
    <div className={styles.error} role="alert">
      {message}
    </div>
  ) : null;
}
export function TaskEmpty({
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

export function TaskDialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  sheet = false,
  pending = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  children: ReactNode;
  sheet?: boolean;
  pending?: boolean;
}) {
  const returnFocus = useRef<HTMLElement | null>(null);
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!pending) onOpenChange(next);
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className={styles.overlay} />
        <Dialog.Content
          className={`${styles.dialog} ${sheet ? styles.sheet : ""}`}
          onOpenAutoFocus={() => {
            returnFocus.current = document.activeElement as HTMLElement;
          }}
          onCloseAutoFocus={(event) => {
            if (returnFocus.current?.isConnected) {
              event.preventDefault();
              returnFocus.current.focus();
            }
          }}
          onEscapeKeyDown={(event) => {
            if (pending) event.preventDefault();
          }}
          onInteractOutside={(event) => event.preventDefault()}
        >
          <div className={styles.dialogHeader}>
            <div>
              <Dialog.Title className={styles.dialogTitle}>
                {title}
              </Dialog.Title>
              <Dialog.Description className={styles.dialogDescription}>
                {description}
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <TaskButton aria-label="Close dialog" disabled={pending}>
                <XIcon size={16} aria-hidden="true" />
              </TaskButton>
            </Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function TaskConfirmation({
  open,
  onOpenChange,
  title,
  description,
  pending,
  onConfirm,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  pending: boolean;
  onConfirm: () => void;
  children?: ReactNode;
}) {
  const returnFocus = useRef<HTMLElement | null>(null);
  return (
    <AlertDialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!pending) onOpenChange(next);
      }}
    >
      <AlertDialog.Portal>
        <AlertDialog.Overlay className={styles.overlay} />
        <AlertDialog.Content
          className={styles.dialog}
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
          <AlertDialog.Title className={styles.dialogTitle}>
            {title}
          </AlertDialog.Title>
          <AlertDialog.Description className={styles.dialogDescription}>
            {description}
          </AlertDialog.Description>
          {children}
          <div className={styles.dialogFooter}>
            <AlertDialog.Cancel asChild>
              <TaskButton disabled={pending}>Cancel</TaskButton>
            </AlertDialog.Cancel>
            <TaskButton variant="danger" disabled={pending} onClick={onConfirm}>
              {pending ? "Stopping…" : "Stop task"}
            </TaskButton>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}

export function TaskCheckbox({
  checked,
  onCheckedChange,
  label,
  disabled = false,
}: {
  checked: boolean;
  onCheckedChange: (value: boolean) => void;
  label: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label className={styles.checkboxLabel}>
      <Checkbox.Root
        className={styles.checkbox}
        checked={checked}
        onCheckedChange={(value) => onCheckedChange(value === true)}
        disabled={disabled}
      >
        <Checkbox.Indicator>
          <CheckIcon size={12} weight="bold" />
        </Checkbox.Indicator>
      </Checkbox.Root>
      <span>{label}</span>
    </label>
  );
}

export function TaskTabs({
  value,
  onValueChange,
  header,
  feedback,
  tabs,
}: {
  value: string;
  onValueChange: (value: string) => void;
  header: ReactNode;
  feedback: ReactNode;
  tabs: { value: string; label: ReactNode; content: ReactNode; fill?: boolean }[];
}) {
  const fill = tabs.find((tab) => tab.value === value)?.fill;
  return (
    <Tabs.Root value={value} onValueChange={onValueChange} activationMode="manual" className={styles.detailTabs} data-fill={fill}>
      <header className="sticky top-0 z-10 flex min-w-0 shrink-0 flex-col gap-2 border-b bg-background/95 px-4 py-2.5 backdrop-blur lg:px-6">
        {header}
        <TabsList aria-label="Task sections">
          {tabs.map((tab) => <TabsTrigger key={tab.value} value={tab.value}>{tab.label}</TabsTrigger>)}
        </TabsList>
      </header>
      <div className={`${styles.detailBody} p-4 lg:p-6`}>
        {feedback}
        {tabs.map((tab) => (
          <Tabs.Content className={styles.detailPanel} key={tab.value} value={tab.value} tabIndex={-1}>
            {tab.content}
          </Tabs.Content>
        ))}
      </div>
    </Tabs.Root>
  );
}

export function TaskTable<T>({
  rows,
  columns,
  label,
}: {
  rows: T[];
  columns: ColumnDef<T>[];
  label: string;
}) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    state: { sorting },
    onSortingChange: setSorting,
  });
  return (
    <div className={styles.tableScroll} tabIndex={0} aria-label={label}>
      <table className={styles.table}>
        <thead>
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id}>
              {group.headers.map((header) => (
                <th
                  key={header.id}
                  aria-sort={
                    header.column.getIsSorted() === "asc"
                      ? "ascending"
                      : header.column.getIsSorted() === "desc"
                        ? "descending"
                        : undefined
                  }
                >
                  {header.column.getCanSort() ? (
                    <button onClick={header.column.getToggleSortingHandler()}>
                      {flexRender(
                        header.column.columnDef.header,
                        header.getContext(),
                      )}
                      <CaretUpDownIcon size={13} aria-hidden="true" />
                    </button>
                  ) : (
                    flexRender(
                      header.column.columnDef.header,
                      header.getContext(),
                    )
                  )}
                </th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr key={row.id}>
              {row.getVisibleCells().map((cell) => (
                <td key={cell.id}>
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function TaskPager({
  more,
  loading,
  onNext,
  onPrevious,
  canPrevious = false,
}: {
  more: boolean;
  loading: boolean;
  onNext: () => void;
  onPrevious?: () => void;
  canPrevious?: boolean;
}) {
  if (!more && !canPrevious) return null;
  return (
    <div className={styles.pager}>
      {onPrevious && (
        <TaskButton disabled={!canPrevious || loading} onClick={onPrevious}>
          Previous
        </TaskButton>
      )}
      <TaskButton disabled={!more || loading} onClick={onNext}>
        {loading ? "Loading…" : "Load more"}
      </TaskButton>
    </div>
  );
}
