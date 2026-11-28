"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { ChevronLeft, ChevronRight, Loader2, X } from "lucide-react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { JsonView, defaultStyles } from "react-json-view-lite";
import "react-json-view-lite/dist/index.css";
import {
  forwardRef,
  type ButtonHTMLAttributes,
  type HTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { statusLabels } from "@/lib/task-types";
import { cn } from "@/lib/utils";

/* ---------- Button ---------- */
const BUTTON = {
  primary: "bg-brand text-brand-foreground hover:bg-brand-hover shadow-sm",
  outline: "border border-border bg-card hover:bg-accent",
  ghost: "text-muted-foreground hover:bg-accent hover:text-foreground",
  danger: "bg-danger text-white hover:bg-red-700 shadow-sm",
  "danger-outline": "border border-red-200 bg-card text-danger hover:bg-red-50",
};
const SIZE = { sm: "h-8 px-3 text-xs", md: "h-9 px-4", icon: "h-8 w-8", xs: "h-7 px-2 text-xs" };
export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof BUTTON;
  size?: keyof typeof SIZE;
  loading?: boolean;
};
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "outline", size = "sm", loading, className, children, disabled, type = "button", ...props },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      className={cn(
        "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-md text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:pointer-events-none disabled:opacity-50",
        SIZE[size],
        BUTTON[variant],
        className,
      )}
      {...props}
    >
      {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
      {children}
    </button>
  );
});
export const linkButton = (variant: keyof typeof BUTTON = "outline", size: keyof typeof SIZE = "sm") =>
  cn(
    "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-md text-sm font-medium transition-colors",
    SIZE[size],
    BUTTON[variant],
  );

/* ---------- Card / section ---------- */
export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-lg border border-border bg-card shadow-[0_1px_2px_rgba(16,24,40,0.04)]", className)} {...props} />;
}
export function Section({
  title, icon, extra, actions, children, className, bodyClassName,
}: {
  title: ReactNode;
  icon?: ReactNode;
  extra?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <Card className={className}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          {icon && <span className="text-muted-foreground">{icon}</span>}
          <h2 className="text-sm font-semibold">{title}</h2>
          {extra && <span className="text-xs text-muted-foreground">{extra}</span>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      <div className={cn("p-4", bodyClassName)}>{children}</div>
    </Card>
  );
}

/* ---------- Form controls ---------- */
const FIELD =
  "w-full rounded-md border border-border bg-input px-3 text-sm placeholder:text-muted-foreground/70 focus:border-brand focus:outline-none focus:ring-2 focus:ring-ring/20 disabled:opacity-60";
export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cn(FIELD, "h-9", className)} {...props} />;
}
export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn(FIELD, "py-2 leading-relaxed", className)} {...props} />;
}
export function Select({
  className, options, ...props
}: SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[] }) {
  return (
    <select className={cn(FIELD, "h-9 w-auto pr-8", className)} {...props}>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}
export function Checkbox({
  checked, onChange, label, disabled, className,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: ReactNode;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <label className={cn("inline-flex cursor-pointer select-none items-center gap-2 text-sm", disabled && "cursor-not-allowed opacity-60", className)}>
      <input
        type="checkbox"
        className="h-4 w-4 rounded border-border accent-[var(--brand)]"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>{label}</span>
    </label>
  );
}
export function Switch({
  checked, onChange, disabled, label, size = "md",
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  /** Accessible name. */
  label: string;
  size?: "sm" | "md";
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        onChange(!checked);
      }}
      className={cn(
        "relative inline-flex shrink-0 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-4 w-7" : "h-5 w-9",
        checked ? "bg-brand" : "bg-slate-300",
      )}
    >
      <span
        className={cn(
          "inline-block rounded-full bg-white shadow transition-transform",
          size === "sm" ? "h-3 w-3" : "h-4 w-4",
          checked ? (size === "sm" ? "translate-x-3.5" : "translate-x-[18px]") : "translate-x-0.5",
        )}
      />
    </button>
  );
}

export function Field({ label, hint, help, children }: { label: ReactNode; hint?: ReactNode; help?: ReactNode; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-sm font-medium">{label}</span>
        {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
      </div>
      {children}
      {help && <p className="text-xs leading-relaxed text-muted-foreground">{help}</p>}
    </div>
  );
}

/* ---------- Status pill ---------- */
const TONE = {
  green: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  amber: "bg-amber-50 text-amber-700 ring-amber-600/20",
  blue: "bg-blue-50 text-blue-700 ring-blue-600/20",
  red: "bg-red-50 text-red-700 ring-red-600/20",
  violet: "bg-violet-50 text-violet-700 ring-violet-600/20",
  gray: "bg-slate-100 text-slate-600 ring-slate-500/20",
};
const STATUS_TONE: Record<string, keyof typeof TONE> = {
  running: "blue", queued: "amber", pausing: "amber", paused: "amber", stopping: "amber",
  ready: "violet", draft: "gray", open: "violet", in_progress: "blue",
  achieved: "green", completed: "green", met: "green", done: "green", confirmed: "green", succeeded: "green",
  reproducible: "red", fixed: "green", active: "green",
  stopped: "red", failed: "red", cancelled: "gray", interrupted: "red", timeout: "red", stalled: "red",
  blocked: "red", exhausted: "amber", error: "red", candidate: "amber",
  model_error: "red", tool_error: "red", model_request: "gray", model_response: "violet", tool_start: "blue", tool_end: "green",
  // Attack-surface exposure / scan snapshot states
  untested: "gray", testing: "blue", tested: "green", exploited: "red", ignored: "gray", partial: "amber",
};
export function StatusPill({ value, className }: { value: string; className?: string }) {
  const key = value?.toLowerCase?.() ?? "";
  const live = ["running", "queued", "pausing", "stopping"].includes(key);
  const raw = statusLabels[key] ?? value.replaceAll("_", " ");
  const label = raw ? raw[0].toUpperCase() + raw.slice(1) : "";
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset", TONE[STATUS_TONE[key] ?? "gray"], className)}>
      <span className={cn("h-1.5 w-1.5 rounded-full bg-current", live && "animate-pulse-dot")} />
      {label}
    </span>
  );
}

/* ---------- Severity ---------- */
const SEV_STYLE: Record<string, string> = {
  critical: "bg-red-600 text-white",
  high: "bg-orange-500 text-white",
  medium: "bg-amber-400 text-amber-950",
  low: "bg-blue-500 text-white",
  info: "bg-slate-200 text-slate-700",
};
export function SeverityBadge({ severity }: { severity?: string | null }) {
  const s = (severity ?? "").toLowerCase();
  return (
    <span className={cn("inline-flex w-[68px] shrink-0 justify-center rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide", SEV_STYLE[s] ?? "bg-slate-100 text-slate-500")}>
      {SEV_STYLE[s] ? s : "unrated"}
    </span>
  );
}
export function SeverityCounts({ counts }: { counts: { critical?: number; high?: number; medium?: number; low?: number } }) {
  const items = (["critical", "high", "medium", "low"] as const).map((s) => [s, counts[s] ?? 0] as const);
  return (
    <div className="flex items-center gap-1" title="Critical / High / Medium / Low · confirmed findings">
      {items.map(([s, n]) => (
        <span key={s} className={cn("min-w-[22px] rounded px-1 py-0.5 text-center font-mono text-[11px] font-semibold", n ? SEV_STYLE[s] : "bg-slate-100 text-slate-400")}>
          {n}
        </span>
      ))}
    </div>
  );
}

/* ---------- Metric / progress ---------- */
export function Metric({ label, value, hint, icon }: { label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode }) {
  return (
    <Card className="flex min-w-0 flex-col p-4">
      <div className="flex items-start justify-between gap-2">
        <p className="truncate text-xs font-medium text-muted-foreground">{label}</p>
        {icon && <span className="text-muted-foreground">{icon}</span>}
      </div>
      <div className="mt-1.5 text-2xl font-semibold tabular-nums tracking-tight">{value}</div>
      {hint && <div className="mt-1 truncate text-xs text-muted-foreground">{hint}</div>}
    </Card>
  );
}
export function Progress({ value, max = 100, className }: { value: number; max?: number; className?: string }) {
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0;
  return (
    <div className={cn("h-1.5 w-full overflow-hidden rounded-full bg-slate-100", className)}>
      <div className="h-full rounded-full bg-brand transition-all" style={{ width: `${pct}%` }} />
    </div>
  );
}

/* ---------- Feedback ---------- */
export function Empty({ title, children, className }: { title: string; children?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-col items-center justify-center gap-1 px-6 py-12 text-center", className)}>
      <p className="text-sm font-medium">{title}</p>
      {children && <p className="max-w-md text-sm text-muted-foreground">{children}</p>}
    </div>
  );
}
export function ErrorText({ message }: { message?: string | null }) {
  if (!message) return null;
  return (
    <div role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
      {message}
    </div>
  );
}
export function Notice({ children }: { children: ReactNode }) {
  return <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">{children}</p>;
}

/* ---------- Pager ---------- */
export function Pager({
  more, canPrevious = false, loading, onPrevious, onNext, children,
}: {
  more: boolean;
  canPrevious?: boolean;
  loading?: boolean;
  onPrevious?: () => void;
  onNext: () => void;
  children?: ReactNode;
}) {
  if (!more && !canPrevious && !children) return null;
  return (
    <div className="flex items-center justify-between gap-2 border-t border-border px-4 py-2 text-xs text-muted-foreground">
      <div>{children}</div>
      {(more || canPrevious) && (
        <div className="flex gap-1">
          <Button size="icon" aria-label="Previous page" disabled={!canPrevious || loading} onClick={onPrevious}>
            <ChevronLeft className="h-4 w-4" />
          </Button>
          <Button size="icon" aria-label="Next page" disabled={!more || loading} onClick={onNext}>
            <ChevronRight className="h-4 w-4" />
          </Button>
        </div>
      )}
    </div>
  );
}

/* ---------- Rendered content ---------- */
export function MarkdownView({ value }: { value: string }) {
  if (!value) return null;
  return (
    <div className="prose-dream">
      <Markdown remarkPlugins={[remarkGfm]} skipHtml components={{ img: () => null }}>
        {value}
      </Markdown>
    </div>
  );
}
export function JsonBlock({ value }: { value: unknown }) {
  return (
    <div className="max-h-[50vh] overflow-auto rounded-md border border-border bg-muted/50 p-2">
      <JsonView
        data={value && typeof value === "object" ? (value as object) : { value }}
        style={{ ...defaultStyles, container: "json-tree", label: "json-label" }}
        shouldExpandNode={(level) => level < 2}
      />
    </div>
  );
}

/* ---------- Dialogs ---------- */
export function Dialog({
  open, onOpenChange, title, description, children, size = "md",
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  /** md / lg = centered dialog, sheet = wide right-side panel. */
  size?: "md" | "lg" | "sheet";
}) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-slate-900/30" />
        <DialogPrimitive.Content
          {...(description ? {} : { "aria-describedby": undefined })}
          className={cn(
            "fixed z-50 flex flex-col bg-card shadow-2xl focus:outline-none",
            size === "sheet"
              ? "inset-y-0 right-0 w-[min(760px,100vw)] border-l border-border"
              : cn(
                  "left-1/2 top-1/2 max-h-[90vh] -translate-x-1/2 -translate-y-1/2 rounded-xl border border-border",
                  size === "lg" ? "h-[min(780px,90vh)] w-[min(920px,calc(100vw-2rem))]" : "w-[min(620px,calc(100vw-2rem))]",
                ),
          )}
        >
          <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
            <div className="min-w-0">
              <DialogPrimitive.Title className="break-words text-base font-semibold">{title}</DialogPrimitive.Title>
              {description && <DialogPrimitive.Description className="mt-1 text-sm text-muted-foreground">{description}</DialogPrimitive.Description>}
            </div>
            <DialogPrimitive.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Close">
                <X className="h-4 w-4" />
              </Button>
            </DialogPrimitive.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
export function Confirm({
  open, onOpenChange, title, description, confirmLabel, pending, onConfirm, children, danger = true,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel: string;
  pending?: boolean;
  onConfirm: () => void;
  children?: ReactNode;
  danger?: boolean;
}) {
  return (
    <Dialog open={open} onOpenChange={(v) => !pending && onOpenChange(v)} title={title} description={description}>
      <div className="space-y-3">
        {children}
        <div className="flex justify-end gap-2 pt-1">
          <Button disabled={pending} onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant={danger ? "danger" : "primary"} loading={pending} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

/* ---------- Table helpers ---------- */
export function Th({ children, className }: { children?: ReactNode; className?: string }) {
  return <th className={cn("whitespace-nowrap px-3 py-2 text-left text-xs font-medium text-muted-foreground", className)}>{children}</th>;
}
export function Td({ children, className }: { children?: ReactNode; className?: string }) {
  return <td className={cn("px-3 py-2.5 align-middle", className)}>{children}</td>;
}
