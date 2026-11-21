"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Download,
  FilterX,
  ListChecks,
  Paperclip,
  RadioTower,
  Search,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import {
  Button,
  Check,
  Confirm,
  EditorTabs,
  ErrorMessage,
  Field,
  Input,
  PageHeading,
  Refresh,
  Select,
  Sheet,
  Tag,
  Textarea,
} from "../system/system-ui";
import { GovernanceEmpty, GovernanceTable } from "../system/governance-ui";
import { useTaskList, TaskPicker } from "./task-picker";
import styles from "../system/system.module.css";
import traffic from "./traffic.module.css";

type Capture = {
  bytes: number;
  binary: boolean;
  preview_only: boolean;
  sha256?: string;
  encoding?: string;
};
type Message = {
  body?: string;
  capture?: Capture;
  headers?: Record<string, string>;
  header_pairs?: string[][];
  http_version?: string;
  reason?: string;
  body_representation?: string;
};
type Flow = {
  id: string;
  task_id: string;
  node_id: string | null;
  method: string;
  url: string;
  status: number | null;
  created_at: string;
  host: string | null;
  port: number | null;
  request_length: number | null;
  response_length: number | null;
  resp_len: number;
  content_type: string;
};
type FlowDetail = {
  id: string;
  node_id: string | null;
  method: string;
  url: string;
  status: number | null;
  created_at: string;
  request: Message;
  response: Message;
};
type TrafficPageData = {
  traffic: Flow[];
  total: number;
  has_more: boolean;
  next_page?: number | null;
};
type Host = {
  host: string | null;
  port: number | null;
  flows: number;
  response_bytes: number;
};
type Chunk = {
  text: string;
  base64: string;
  offset: number;
  bytes: number;
  total: number;
  next_offset: number | null;
};
type Runtime = { proxy_enabled: boolean; proxy_port: number };
type FindingNode = {
  id: string;
  kind: string;
  payload: { title?: string; severity?: string } | null;
};
type ResendResult = {
  evidence_id: number | null;
  url: string;
  status: number;
  headers: Record<string, string>;
  body: string;
  body_length: number;
};
type SortField = "time" | "status" | "size";
type Sort = { field: SortField; direction: "asc" | "desc" };
type DeleteRequest =
  | { kind: "filter"; host: string }
  | { kind: "hosts"; hosts: string[] };

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"];
const PAGE_SIZES = [25, 50, 100, 200];
const STATUS_BUCKETS = ["2xx", "3xx", "4xx", "5xx"];
const TIME_FORMAT = new Intl.DateTimeFormat("en-GB", {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
const FULL_TIME_FORMAT = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium",
  timeStyle: "medium",
});

function useDebounced<T>(value: T, delay = 300) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

async function readJson<T>(input: string, init?: RequestInit): Promise<T> {
  const response = await fetch(input, { cache: "no-store", ...init });
  const data = await response.json().catch(() => null);
  if (!response.ok)
    throw new Error(
      (data as { detail?: string } | null)?.detail ||
        "Could not load captured traffic.",
    );
  return data as T;
}

function exactAuthority(host: string, port: number | null) {
  const value = host.includes(":") ? `[${host}]` : host;
  return port == null ? value : `${value}:${port}`;
}

function displayAuthority(host: string | null, port: number | null) {
  if (!host) return "—";
  const value = host.includes(":") ? `[${host}]` : host;
  return port == null || port === 80 || port === 443
    ? value
    : `${value}:${port}`;
}

function tone(status: number | null): "neutral" | "green" | "amber" | "blue" | "red" {
  return status == null
    ? "neutral"
    : status >= 500
      ? "red"
      : status >= 400
        ? "amber"
        : status >= 300
          ? "blue"
          : status >= 200
            ? "green"
            : "neutral";
}

function formatTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : TIME_FORMAT.format(date);
}

function formatFullTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : FULL_TIME_FORMAT.format(date);
}

function formatBytes(value: number) {
  if (!value) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const index = Math.min(
    Math.floor(Math.log(value) / Math.log(1024)),
    units.length - 1,
  );
  const scaled = value / 1024 ** index;
  return `${index === 0 ? scaled : scaled.toFixed(1)} ${units[index]}`;
}

function formatNumber(value: number) {
  return new Intl.NumberFormat("en").format(value);
}

function countOf(value: number, singular: string, plural = `${singular}s`) {
  return `${formatNumber(value)} ${value === 1 ? singular : plural}`;
}

function truncate(value: string, max = 120) {
  return value.length > max ? `${value.slice(0, max - 1)}…` : value;
}

function mime(value: string) {
  return value ? value.split(";")[0].trim() : "";
}

function headerPairs(message: Message): string[][] {
  return message.header_pairs ?? Object.entries(message.headers ?? {});
}

function headerText(message: Message) {
  const pairs = headerPairs(message);
  return pairs.length
    ? pairs.map(([name, value]) => `${name}: ${value}`).join("\r\n")
    : "";
}

function requestHead(flow: FlowDetail, message: Message) {
  let target = flow.url;
  try {
    const url = new URL(flow.url);
    target = `${url.pathname || "/"}${url.search}`;
  } catch {
    /* Keep the saved URL when it is not absolute. */
  }
  return `${flow.method} ${target} ${message.http_version ?? "HTTP/1.1"}\r\n${headerText(message)}\r\n`;
}

function responseHead(flow: FlowDetail, message: Message) {
  const first = `${message.http_version ?? "HTTP/1.1"} ${flow.status ?? 0} ${message.reason ?? ""}`;
  return `${first.trimEnd()}\r\n${headerText(message)}\r\n`;
}

function SortHead({
  label,
  field,
  sort,
  onSort,
  align = false,
}: {
  label: string;
  field: SortField;
  sort: Sort;
  onSort: (field: SortField) => void;
  align?: boolean;
}) {
  const active = sort.field === field;
  const Icon = !active ? ArrowUpDown : sort.direction === "asc" ? ArrowUp : ArrowDown;
  return (
    <button
      type="button"
      className={`${traffic.sortButton} ${align ? traffic.sortRight : ""}`}
      data-active={active}
      onClick={() => onSort(field)}
      aria-label={`Sort by ${label}${active ? `, currently ${sort.direction}ending` : ""}`}
    >
      {label}
      <Icon size={12} aria-hidden="true" />
    </button>
  );
}

function BodyPanel({
  taskId,
  flow,
  side,
  message,
}: {
  taskId: string;
  flow: FlowDetail;
  side: "request" | "response";
  message: Message;
}) {
  const [chunk, setChunk] = useState<Chunk | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const path = `/api/tasks/${taskId}/traffic/${flow.id}/body?side=${side}`;

  useEffect(() => {
    setChunk(null);
    setError(null);
  }, [flow.id, side]);

  async function load(offset: number) {
    setBusy(true);
    try {
      setChunk(
        await readJson<Chunk>(`${path}&offset=${offset}&length=8192`),
      );
      setError(null);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Could not read saved body.",
      );
    } finally {
      setBusy(false);
    }
  }

  const capture = message.capture;
  const download = `${path}&download=true`;
  // Text decoded from a compressed or otherwise binary wire body stays readable;
  // raw stored bytes remain available on request as Base64.
  const decodedPreview =
    capture?.binary &&
    message.body &&
    !message.body.startsWith("[binary body")
      ? message.body
      : null;
  const body = chunk
    ? capture?.binary
      ? chunk.base64
      : chunk.text
    : decodedPreview
      ? null
      : message.body || "(empty body)";

  return (
    <section className={traffic.panel}>
      <div className={traffic.metaRow}>
        <strong className={traffic.panelTitle}>
          {side === "request" ? "Request" : "Response"}
        </strong>
        {capture?.binary && <Tag tone="violet">Binary</Tag>}
        {capture?.preview_only && <Tag tone="blue">Preview</Tag>}
        {message.body_representation === "decoded" && (
          <Tag tone="amber">Decoded</Tag>
        )}
        <span className={traffic.muted}>
          {capture
            ? `${formatBytes(capture.bytes)} stored`
            : "Legacy saved body"}
        </span>
      </div>
      <pre className={`${styles.code} ${traffic.headBlock}`}>
        {side === "request" ? requestHead(flow, message) : responseHead(flow, message)}
      </pre>
      <div className={traffic.bodyToolbar}>
        <a className={styles.textButton} href={download}>
          Download body
        </a>
        <a className={styles.textButton} href={`${download}&raw=true`}>
          Download HTTP
        </a>
        <button
          type="button"
          className={styles.textButton}
          disabled={busy}
          onClick={() => void load(0)}
        >
          {chunk
            ? "Reload raw bytes"
            : capture?.binary
              ? "Read raw bytes"
              : "Read first 8 KiB"}
        </button>
        {chunk?.next_offset != null && (
          <button
            type="button"
            className={styles.textButton}
            disabled={busy}
            onClick={() => void load(chunk.next_offset!)}
          >
            Next 8 KiB
          </button>
        )}
        {chunk && (
          <span className={traffic.bytes}>
            Bytes {chunk.offset}–{chunk.offset + chunk.bytes} of {chunk.total}
          </span>
        )}
        {busy && <span className={traffic.muted}>Loading…</span>}
      </div>
      <ErrorMessage message={error} />
      {decodedPreview && (
        <>
          <span className={traffic.blockLabel}>Decoded preview</span>
          <pre className={`${styles.code} ${traffic.bodyBlock}`}>
            {decodedPreview}
          </pre>
        </>
      )}
      {body !== null && (
        <pre className={`${styles.code} ${traffic.bodyBlock}`}>{body}</pre>
      )}
      {!chunk && decodedPreview && (
        <p className={traffic.note}>
          Read raw bytes to inspect the stored Base64 body, or download the
          original file.
        </p>
      )}
      {capture?.binary && (chunk || !decodedPreview) && (
        <p className={traffic.note}>
          Binary bytes are shown as Base64. Download the body to inspect the
          original file.
        </p>
      )}
      {message.body_representation === "decoded" && (
        <p className={traffic.note}>
          The fallback recorder stored a decoded body; download headers were
          adjusted to match it.
        </p>
      )}
    </section>
  );
}

export function TrafficPage() {
  const { tasks, error: taskError } = useTaskList();
  const [taskId, setTaskId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [host, setHost] = useState("");
  const [body, setBody] = useState("");
  const [pathText, setPathText] = useState("");
  const [method, setMethod] = useState("");
  const [status, setStatus] = useState("");
  const [minimum, setMinimum] = useState("");
  const [maximum, setMaximum] = useState("");
  const [sort, setSort] = useState<Sort>({ field: "time", direction: "desc" });
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(50);
  const [version, setVersion] = useState(0);
  const [snapshot, setSnapshot] = useState<{
    url: string;
    data: TrafficPageData;
  } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [detail, setDetail] = useState<FlowDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Flow | null>(null);
  const [tab, setTab] = useState("request");
  const [hostSnapshot, setHostSnapshot] = useState<{
    url: string;
    hosts: Host[];
  } | null>(null);
  const [hostsError, setHostsError] = useState<string | null>(null);
  const [hostSheet, setHostSheet] = useState(false);
  const [selectedHosts, setSelectedHosts] = useState<Set<string>>(
    () => new Set(),
  );
  const [deleteRequest, setDeleteRequest] = useState<DeleteRequest | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [checked, setChecked] = useState<Set<string>>(() => new Set());
  const [linkSheet, setLinkSheet] = useState(false);
  const [linkFindings, setLinkFindings] = useState<FindingNode[] | null>(null);
  const [linkError, setLinkError] = useState<string | null>(null);
  const [linkSelected, setLinkSelected] = useState<string | null>(null);
  const [linkBusy, setLinkBusy] = useState(false);
  const [resendOpen, setResendOpen] = useState(false);
  const [resendDraft, setResendDraft] = useState({
    method: "GET",
    url: "",
    headers: "",
    body: "",
  });
  const [resendBusy, setResendBusy] = useState(false);
  const [resendError, setResendError] = useState<string | null>(null);
  const [resendResult, setResendResult] = useState<ResendResult | null>(null);
  const [runtime, setRuntime] = useState<Runtime | null>(null);
  const detailSequence = useRef(0);

  const queryQ = useDebounced(query);
  const hostQ = useDebounced(host);
  const bodyQ = useDebounced(body);
  const pathQ = useDebounced(pathText);
  const minimumQ = useDebounced(minimum);
  const maximumQ = useDebounced(maximum);

  useEffect(() => {
    setPage(0);
  }, [queryQ, hostQ, bodyQ, pathQ, method, status, minimumQ, maximumQ, size, sort.field, sort.direction]);

  const url = useMemo(() => {
    const params = new URLSearchParams({
      page: String(page),
      limit: String(size),
      sort: sort.field,
      order: sort.direction,
    });
    if (queryQ) params.set("q", queryQ);
    if (hostQ) params.set("host", hostQ);
    if (bodyQ) params.set("body_contains", bodyQ);
    if (pathQ) params.set("contains", pathQ);
    if (method) params.set("method", method);
    if (status) params.set("status", status);
    if (minimumQ) params.set("resp_min", minimumQ);
    if (maximumQ) params.set("resp_max", maximumQ);
    return taskId
      ? `/api/tasks/${taskId}/traffic?${params}`
      : `/api/system/traffic?${params}`;
  }, [taskId, page, size, sort.field, sort.direction, queryQ, hostQ, bodyQ, pathQ, method, status, minimumQ, maximumQ]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    void readJson<TrafficPageData>(url, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) {
          setSnapshot({ url, data });
          setError(null);
        }
      })
      .catch((cause) => {
        if (
          !controller.signal.aborted &&
          cause instanceof Error &&
          cause.name !== "AbortError"
        )
          setError(cause.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [url, version]);

  // Only the newest page refreshes on its own so paging through history is stable.
  useEffect(() => {
    if (page !== 0) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) setVersion((value) => value + 1);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [page]);

  const hostsUrl = taskId
    ? `/api/system/traffic/hosts?task_id=${taskId}`
    : "/api/system/traffic/hosts";
  useEffect(() => {
    const controller = new AbortController();
    void readJson<{ hosts: Host[] }>(hostsUrl, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        setHostSnapshot({
          url: hostsUrl,
          hosts: (result.hosts ?? []).filter((row) => row.host),
        });
        setHostsError(null);
      })
      .catch((cause) => {
        if (
          !controller.signal.aborted &&
          cause instanceof Error &&
          cause.name !== "AbortError"
        )
          setHostsError(cause.message);
      });
    return () => controller.abort();
  }, [hostsUrl, version]);

  useEffect(() => {
    let alive = true;
    void readJson<{ runtime: Runtime }>("/api/system/catalog")
      .then((result) => {
        if (alive && result.runtime) setRuntime(result.runtime);
      })
      .catch(() => {
        /* The capture chip is optional when the catalog is unavailable. */
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    const sequence = ++detailSequence.current;
    if (!selected) {
      setDetail(null);
      setDetailLoading(false);
      setDetailError(null);
      return;
    }
    setDetail(null);
    setDetailError(null);
    setDetailLoading(true);
    void readJson<FlowDetail>(
      `/api/tasks/${selected.task_id}/traffic/${selected.id}`,
    )
      .then((data) => {
        if (sequence === detailSequence.current) setDetail(data);
      })
      .catch((cause) => {
        if (sequence === detailSequence.current)
          setDetailError(
            cause instanceof Error
              ? cause.message
              : "Could not load this exchange.",
          );
      })
      .finally(() => {
        if (sequence === detailSequence.current) setDetailLoading(false);
      });
  }, [selected]);

  const data = snapshot?.data ?? null;
  const hosts = hostSnapshot?.url === hostsUrl ? hostSnapshot.hosts : null;
  const rows = data?.traffic ?? [];
  const total = data?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / size));
  const rangeStart = total === 0 ? 0 : page * size + 1;
  const rangeEnd = page * size + rows.length;
  const hostKeys = useMemo(
    () =>
      hosts
        ? hosts.flatMap((row) =>
            row.host ? [exactAuthority(row.host, row.port)] : [],
          )
        : [],
    [hosts],
  );
  const allHostsSelected =
    hostKeys.length > 0 && hostKeys.every((key) => selectedHosts.has(key));
  const hostFlowCount =
    hosts?.reduce((sum, row) => sum + row.flows, 0) ?? 0;
  const hostByteCount =
    hosts?.reduce((sum, row) => sum + row.response_bytes, 0) ?? 0;
  const hasAdvanced =
    Boolean(bodyQ || pathQ || minimumQ || maximumQ) || status !== "";
  const scope = taskId ? `task #${taskId}` : "all tasks";

  useEffect(() => {
    if (!hosts) return;
    const available = new Set(hostKeys);
    setSelectedHosts((previous) => {
      const next = new Set([...previous].filter((key) => available.has(key)));
      return next.size === previous.size ? previous : next;
    });
  }, [hosts, hostKeys]);

  function openFlow(flow: Flow) {
    setSelected(flow);
    setTab("request");
  }

  function toggleSort(field: SortField) {
    setSort((previous) =>
      previous.field === field
        ? {
            field,
            direction: previous.direction === "asc" ? "desc" : "asc",
          }
        : { field, direction: "desc" },
    );
  }

  function changeTask(next: string | null) {
    setTaskId(next);
    setSnapshot(null);
    setPage(0);
    setSelected(null);
    setSelectedHosts(new Set());
    setChecked(new Set());
    setLinkSheet(false);
    setLinkFindings(null);
    setLinkSelected(null);
    setHostSheet(false);
  }

  function resetAdvanced() {
    setBody("");
    setPathText("");
    setStatus("");
    setMinimum("");
    setMaximum("");
    setPage(0);
  }

  function exportHar() {
    const params = new URLSearchParams();
    if (taskId) params.set("task_id", taskId);
    if (queryQ) params.set("q", queryQ);
    if (hostQ) params.set("host", hostQ);
    if (pathQ) params.set("contains", pathQ);
    if (bodyQ) params.set("body_contains", bodyQ);
    if (method) params.set("method", method);
    if (status) params.set("status", status);
    if (minimumQ) params.set("resp_min", minimumQ);
    if (maximumQ) params.set("resp_max", maximumQ);
    window.location.assign(`/api/system/traffic/export?${params}`);
  }

  function toggleChecked(id: string) {
    setChecked((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function openLinkSheet() {
    if (!taskId) return;
    setLinkFindings(null);
    setLinkError(null);
    setLinkSelected(null);
    setLinkSheet(true);
    void readJson<{ nodes: FindingNode[] }>(
      `/api/tasks/${taskId}/nodes?kind=finding&limit=100`,
    )
      .then((result) => setLinkFindings(result.nodes ?? []))
      .catch((cause) =>
        setLinkError(
          cause instanceof Error ? cause.message : "Could not load findings.",
        ),
      );
  }

  async function bindSelected() {
    if (!taskId || !linkSelected || checked.size === 0) return;
    setLinkBusy(true);
    setLinkError(null);
    try {
      await readJson<{ added: number }>(
        `/api/tasks/${taskId}/findings/${linkSelected}/evidence`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            traffic_refs: [...checked].map((id) => ({
              traffic_id: Number(id),
            })),
          }),
        },
      );
      toast.success(
        `Linked ${countOf(checked.size, "exchange")} to finding #${linkSelected}`,
      );
      setChecked(new Set());
      setLinkSheet(false);
    } catch (cause) {
      setLinkError(
        cause instanceof Error ? cause.message : "Could not link evidence.",
      );
    } finally {
      setLinkBusy(false);
    }
  }

  async function copyUrl(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      toast.success("URL copied");
    } catch {
      toast.error("Could not copy the URL");
    }
  }

  function openResend() {
    if (!selected || !detail) return;
    setResendError(null);
    setResendResult(null);
    setResendDraft({
      method: detail.method || "GET",
      url: detail.url,
      headers: headerText(detail.request),
      body: detail.request.body ?? "",
    });
    setResendOpen(true);
  }

  async function sendResend() {
    if (!selected) return;
    setResendBusy(true);
    setResendError(null);
    setResendResult(null);
    try {
      const pairs: string[][] = [];
      for (const raw of resendDraft.headers.split(/\r?\n/)) {
        const line = raw.trim();
        if (!line || line.startsWith("//")) continue;
        const index = line.indexOf(":");
        if (index < 1)
          throw new Error(`Malformed header line: ${truncate(line, 60)}`);
        pairs.push([line.slice(0, index).trim(), line.slice(index + 1).trim()]);
      }
      const result = await readJson<ResendResult>(
        `/api/tasks/${selected.task_id}/traffic/resend`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            method: resendDraft.method,
            url: resendDraft.url,
            headers: pairs,
            body: resendDraft.body,
          }),
        },
      );
      setResendResult(result);
      setVersion((value) => value + 1);
      toast.success(`Resent ${resendDraft.method} — status ${result.status}`);
    } catch (cause) {
      setResendError(
        cause instanceof Error ? cause.message : "Could not resend the request.",
      );
    } finally {
      setResendBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleteRequest) return;
    setDeleting(true);
    try {
      const hostsToRemove =
        deleteRequest.kind === "hosts"
          ? deleteRequest.hosts
          : [deleteRequest.host];
      const target = taskId
        ? `/api/system/traffic/hosts?task_id=${taskId}`
        : "/api/system/traffic/hosts";
      const result = await readJson<{ deleted: number }>(target, {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ hosts: hostsToRemove }),
      });
      setDeleteRequest(null);
      setSelectedHosts(new Set());
      setSelected(null);
      setDetail(null);
      setPage(0);
      setVersion((value) => value + 1);
      toast.success(
        `Removed ${formatNumber(result.deleted ?? 0)} captured ${
          result.deleted === 1 ? "exchange" : "exchanges"
        }`,
      );
    } catch (cause) {
      const message =
        cause instanceof Error
          ? cause.message
          : "Could not remove captured traffic.";
      setError(message);
      toast.error(message);
    } finally {
      setDeleting(false);
    }
  }

  const headers: (string | { label: string; content: ReactNode })[] = [];
  if (taskId) {
    const allChecked =
      rows.length > 0 && rows.every((flow) => checked.has(flow.id));
    headers.push({
      label: "Select",
      content: (
        <Check
          checked={allChecked}
          onCheckedChange={(value) =>
            setChecked(
              value ? new Set(rows.map((flow) => flow.id)) : new Set(),
            )
          }
          label={<span className="sr-only">Select all on this page</span>}
        />
      ),
    });
  }
  headers.push({
    label: "Time",
    content: (
      <SortHead label="Time" field="time" sort={sort} onSort={toggleSort} />
    ),
  }, "Host");
  if (!taskId) headers.push("Task");
  headers.push(
    "Method",
    "URL",
    {
      label: "Status",
      content: (
        <SortHead
          label="Status"
          field="status"
          sort={sort}
          onSort={toggleSort}
        />
      ),
    },
    "Content-Type",
    {
      label: "Response",
      content: (
        <SortHead
          label="Response"
          field="size"
          sort={sort}
          onSort={toggleSort}
          align
        />
      ),
    },
    { label: "Open", content: <span className="sr-only">Open</span> },
  );

  const deleteDescription =
    deleteRequest?.kind === "hosts"
      ? `Remove all captured exchanges for ${deleteRequest.hosts.length} selected host/port ${
          deleteRequest.hosts.length === 1 ? "entry" : "entries"
        } in ${scope}. Other hosts stay untouched. Bytes pinned to findings remain available.`
      : deleteRequest
        ? `Remove all captured exchanges for ${deleteRequest.host} in ${scope}, regardless of other filters. Other hosts stay untouched. Bytes pinned to findings remain available.`
        : "";

  return (
    <>
      <PageHeading
        title="Traffic"
        description="HTTP exchanges recorded by the task proxy. Inspect stored headers and bytes, or export a HAR without re-sending requests."
      >
        {runtime && (
          <span
            className={traffic.captureChip}
            data-on={runtime.proxy_enabled}
            title={
              runtime.proxy_enabled
                ? "The task proxy is enabled for agent traffic capture"
                : "The task proxy is disabled; only exchanges recorded by tools are stored"
            }
          >
            <RadioTower size={13} aria-hidden="true" />
            {runtime.proxy_enabled ? "Proxy on" : "Proxy off"}
          </span>
        )}
        <span className={traffic.totalCount}>
          {countOf(total, "exchange")}
        </span>
        <Refresh
          busy={loading && !data}
          onClick={() => setVersion((value) => value + 1)}
        />
        <Button
          onClick={exportHar}
          title="Export HAR with the active filters applied (task, host, query, path, body, method, status, size)."
        >
          <Download size={14} aria-hidden="true" />
          Export HAR
        </Button>
        {taskId && (
          <Button
            onClick={openLinkSheet}
            disabled={checked.size === 0}
            title={
              checked.size
                ? `Link ${countOf(checked.size, "selected exchange")} to a finding of task #${taskId}`
                : "Select exchanges in the table first (a task filter is required)"
            }
          >
            <Paperclip size={14} aria-hidden="true" />
            Link to finding{checked.size ? ` (${checked.size})` : ""}
          </Button>
        )}
      </PageHeading>

      <div className={traffic.primaryToolbar}>
        <div className={traffic.taskField}>
          <TaskPicker
            tasks={tasks}
            value={taskId}
            emptyLabel="All tasks"
            onChange={(id) => changeTask(id || null)}
          />
        </div>
        <div className={traffic.hostField}>
          <Input
            aria-label="Exact host or host and port"
            value={host}
            onChange={(event) => setHost(event.target.value)}
            placeholder="Exact host or host:port"
            maxLength={200}
          />
        </div>
        <Button
          variant="danger"
          className={traffic.compactButton}
          disabled={!hostQ || deleting}
          title={
            hostQ
              ? `Remove all saved exchanges for ${hostQ}`
              : "Enter an exact host first"
          }
          onClick={() => setDeleteRequest({ kind: "filter", host: hostQ })}
        >
          <Trash2 size={14} aria-hidden="true" />
          Remove host
        </Button>
        <div className={traffic.searchField}>
          <Search size={15} className={traffic.searchIcon} aria-hidden="true" />
          <Input
            type="search"
            aria-label="Search traffic"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search URL, headers or body…"
            maxLength={200}
          />
        </div>
        <Select
          label="Filter by method"
          value={method}
          onValueChange={(value) => {
            setMethod(value);
            setPage(0);
          }}
          options={[
            { value: "", label: "Any method" },
            ...METHODS.map((item) => ({ value: item, label: item })),
          ]}
        />
        <Select
          label="Rows per page"
          value={String(size)}
          onValueChange={(value) => {
            setSize(Number(value));
            setPage(0);
          }}
          options={PAGE_SIZES.map((value) => ({
            value: String(value),
            label: `${value} / page`,
          }))}
        />
        <Button
          onClick={() => setHostSheet(true)}
          aria-label="Manage captured hosts"
        >
          <ListChecks size={14} aria-hidden="true" />
          Hosts{hosts ? ` (${hosts.length})` : ""}
        </Button>
        <div className={traffic.pager}>
          <span className={traffic.range}>
            {total === 0 ? "0" : `${rangeStart}–${rangeEnd}`} /{" "}
            {formatNumber(total)}
          </span>
          <Button
            className={traffic.pagerButton}
            disabled={page <= 0}
            onClick={() => setPage((value) => Math.max(0, value - 1))}
            aria-label="Previous page"
          >
            <ChevronLeft size={15} />
          </Button>
          <span className={traffic.pageNumber}>
            {page + 1} / {pageCount}
          </span>
          <Button
            className={traffic.pagerButton}
            disabled={page + 1 >= pageCount}
            onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))}
            aria-label="Next page"
          >
            <ChevronRight size={15} />
          </Button>
        </div>
      </div>

      <div className={traffic.advanced}>
        <span className={traffic.advancedLabel}>Filters</span>
        <div className={traffic.bodyField}>
          <Input
            aria-label="Header or body text"
            value={body}
            onChange={(event) => setBody(event.target.value)}
            placeholder="Header or body text"
            maxLength={200}
          />
        </div>
        <div className={traffic.pathField}>
          <Input
            aria-label="URL contains"
            value={pathText}
            onChange={(event) => setPathText(event.target.value)}
            placeholder="URL contains"
            maxLength={200}
          />
        </div>
        <Select
          label="Filter by status class"
          value={status}
          onValueChange={(value) => {
            setStatus(value);
            setPage(0);
          }}
          options={[
            { value: "", label: "Any status" },
            ...STATUS_BUCKETS.map((item) => ({ value: item, label: item })),
          ]}
        />
        <div className={traffic.sizeFields}>
          <span>Response</span>
          <div className={traffic.bytesField}>
            <Input
              aria-label="Minimum response bytes"
              type="number"
              min={0}
              value={minimum}
              onChange={(event) => setMinimum(event.target.value)}
              placeholder="Min"
            />
          </div>
          <span>–</span>
          <div className={traffic.bytesField}>
            <Input
              aria-label="Maximum response bytes"
              type="number"
              min={0}
              value={maximum}
              onChange={(event) => setMaximum(event.target.value)}
              placeholder="Max"
            />
          </div>
        </div>
        {hasAdvanced && (
          <button
            type="button"
            className={styles.textButton}
            onClick={resetAdvanced}
          >
            <FilterX size={14} aria-hidden="true" /> Reset
          </button>
        )}
      </div>

      <ErrorMessage message={taskError ?? error} />
      <div aria-busy={loading && !data}>
        {loading && !data ? (
          <div className={traffic.emptyPanel}>
            <GovernanceEmpty
              icon={<RadioTower size={22} />}
              title="Loading captured traffic…"
            />
          </div>
        ) : !rows.length ? (
          <div className={traffic.emptyPanel}>
            <GovernanceEmpty
              icon={<RadioTower size={22} />}
              title={data ? "No captured traffic" : "Traffic unavailable"}
            >
              {data
                ? "No saved exchanges match the current filters."
                : "Check the Dream services and try again."}
            </GovernanceEmpty>
          </div>
        ) : (
          <>
            <GovernanceTable
              label="Captured traffic"
              headers={headers}
              className={`${traffic.trafficTable} ${taskId ? "" : traffic.allTasks}`}
            >
              {rows.map((flow) => (
                <tr
                  key={flow.id}
                  className={traffic.row}
                  data-active={selected?.id === flow.id}
                  onClick={() => openFlow(flow)}
                >
                  {taskId && (
                    <td
                      className={traffic.selectCell}
                      onClick={(event) => event.stopPropagation()}
                    >
                      <Check
                        checked={checked.has(flow.id)}
                        onCheckedChange={() => toggleChecked(flow.id)}
                        label={
                          <span className="sr-only">
                            Select {flow.method} {flow.url}
                          </span>
                        }
                      />
                    </td>
                  )}
                  <td>
                    <time
                      className={traffic.time}
                      dateTime={flow.created_at}
                      title={formatFullTime(flow.created_at)}
                    >
                      {formatTime(flow.created_at)}
                    </time>
                  </td>
                  <td>
                    <span
                      className={traffic.host}
                      title={
                        flow.host
                          ? exactAuthority(flow.host, flow.port)
                          : undefined
                      }
                    >
                      {displayAuthority(flow.host, flow.port)}
                    </span>
                  </td>
                  {!taskId && <td className={traffic.task}>#{flow.task_id}</td>}
                  <td>
                    <Tag tone="violet">{flow.method}</Tag>
                  </td>
                  <td>
                    <span className={traffic.url} title={flow.url}>
                      {flow.url}
                    </span>
                  </td>
                  <td>
                    <Tag tone={tone(flow.status)}>
                      {flow.status ?? "—"}
                    </Tag>
                  </td>
                  <td>
                    <span
                      className={traffic.contentType}
                      title={flow.content_type || undefined}
                    >
                      {mime(flow.content_type) || "—"}
                    </span>
                  </td>
                  <td className={traffic.size}>
                    {formatBytes(flow.response_length ?? flow.resp_len ?? 0)}
                  </td>
                  <td className={traffic.openCell}>
                    <button
                      type="button"
                      className={traffic.openButton}
                      aria-label={`Open ${flow.method} ${flow.url}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        openFlow(flow);
                      }}
                    >
                      <ChevronRight size={15} />
                    </button>
                  </td>
                </tr>
              ))}
            </GovernanceTable>
            <div className={styles.tableFooter}>
              <span>
                {countOf(total, "matching exchange")} · page {page + 1} of{" "}
                {pageCount} · {size} / page
              </span>
              <div className={styles.actions}>
                <Button
                  disabled={page <= 0 || loading}
                  onClick={() => setPage((value) => Math.max(0, value - 1))}
                >
                  Previous
                </Button>
                <Button
                  disabled={page + 1 >= pageCount || loading}
                  onClick={() =>
                    setPage((value) => Math.min(pageCount - 1, value + 1))
                  }
                >
                  Next
                </Button>
              </div>
            </div>
          </>
        )}
      </div>

      <Sheet
        open={hostSheet}
        onClose={() => setHostSheet(false)}
        title="Captured hosts"
        description="Remove every saved exchange for an exact host and port. Bytes pinned to findings remain available."
        compact
      >
        <div className={traffic.hostSheet}>
          <ErrorMessage message={hostsError} />
          {!hosts ? (
            <p className={traffic.muted}>Loading captured hosts…</p>
          ) : hosts.length === 0 ? (
            <p className={traffic.muted}>No captured hosts in this scope.</p>
          ) : (
            <>
              <div className={traffic.hostSummary}>
                <Check
                  checked={allHostsSelected}
                  onCheckedChange={(checked) =>
                    setSelectedHosts(
                      checked ? new Set(hostKeys) : new Set(),
                    )
                  }
                  label={`Select all ${hosts.length} hosts`}
                />
                <span>
                  {countOf(hostFlowCount, "exchange")} ·{" "}
                  {formatBytes(hostByteCount)}
                </span>
              </div>
              <div className={traffic.hostList}>
                {hosts.map((row) => {
                  if (!row.host) return null;
                  const key = exactAuthority(row.host, row.port);
                  return (
                    <div key={key} className={traffic.hostRow}>
                      <Check
                        checked={selectedHosts.has(key)}
                        onCheckedChange={(checked) =>
                          setSelectedHosts((previous) => {
                            const next = new Set(previous);
                            if (checked) next.add(key);
                            else next.delete(key);
                            return next;
                          })
                        }
                        label={<span className={traffic.mono}>{key}</span>}
                      />
                      <span className={traffic.hostStats}>
                        {formatNumber(row.flows)} ·{" "}
                        {formatBytes(row.response_bytes)}
                      </span>
                    </div>
                  );
                })}
              </div>
              <div className={traffic.hostFooter}>
                <Button
                  variant="danger"
                  disabled={selectedHosts.size === 0}
                  onClick={() => {
                    setHostSheet(false);
                    setDeleteRequest({
                      kind: "hosts",
                      hosts: [...selectedHosts],
                    });
                  }}
                >
                  Remove selected ({selectedHosts.size})
                </Button>
              </div>
            </>
          )}
        </div>
      </Sheet>

      <Sheet
        open={linkSheet}
        onClose={() => setLinkSheet(false)}
        title="Link to finding"
        description={`Attach ${countOf(checked.size, "selected exchange")} to a finding of task #${taskId ?? ""} so the report can cite saved proof.`}
      >
        <div className={traffic.hostSheet}>
          <ErrorMessage message={linkError} />
          {!linkFindings ? (
            <p className={traffic.muted}>
              {linkError ? "Could not load findings." : "Loading findings…"}
            </p>
          ) : linkFindings.length === 0 ? (
            <p className={traffic.muted}>
              This task has no findings yet. Findings are recorded by agent
              workers as the task runs.
            </p>
          ) : (
            <div className={traffic.hostList}>
              {linkFindings.map((finding) => (
                <div key={finding.id} className={traffic.hostRow}>
                  <Check
                    checked={linkSelected === finding.id}
                    onCheckedChange={(value) =>
                      setLinkSelected(value ? finding.id : null)
                    }
                    label={
                      <span>
                        <code>#{finding.id}</code>{" "}
                        {finding.payload?.title?.trim() || "Untitled finding"}
                      </span>
                    }
                  />
                </div>
              ))}
            </div>
          )}
          <div className={traffic.hostFooter}>
            <Button
              disabled={!linkSelected || linkBusy}
              onClick={() => void bindSelected()}
            >
              {linkBusy ? "Linking…" : "Link evidence"}
            </Button>
          </div>
        </div>
      </Sheet>

      <Sheet
        open={selected !== null}
        onClose={() => setSelected(null)}
        title={
          selected
            ? `${selected.method} ${displayAuthority(selected.host, selected.port)}`
            : "Flow detail"
        }
        description={selected ? truncate(selected.url, 160) : ""}
        wide
      >
        {selected && (
          <div className={traffic.sheetBody}>
            <div className={traffic.sheetMeta}>
              <div className={traffic.metaRow}>
                <Tag tone="violet">{selected.method}</Tag>
                <Tag tone={tone(selected.status)}>{selected.status ?? "—"}</Tag>
                <span>{formatFullTime(selected.created_at)}</span>
                {!taskId && (
                  <Link
                    className={traffic.taskLink}
                    href={`/tasks/${selected.task_id}`}
                  >
                    Task #{selected.task_id}
                  </Link>
                )}
                <span className={traffic.grow} />
                <button
                  type="button"
                  className={styles.textButton}
                  onClick={() => void copyUrl(selected.url)}
                >
                  Copy URL
                </button>
                <button
                  type="button"
                  className={styles.textButton}
                  onClick={openResend}
                  disabled={!detail}
                  title="Edit this request and send it again (stays inside the task scope)"
                >
                  Resend
                </button>
              </div>
              <p className={traffic.urlFull}>{selected.url}</p>
              <ErrorMessage message={detailError} />
            </div>
            {detailLoading ? (
              <p className={`${traffic.muted} ${traffic.sheetLoading}`}>
                Loading saved request and response…
              </p>
            ) : detail ? (
              <EditorTabs
                value={tab}
                onChange={setTab}
                label="Request and response"
                tabs={[
                  {
                    key: "request",
                    label: "Request",
                    content: (
                      <BodyPanel
                        taskId={selected.task_id}
                        flow={detail}
                        side="request"
                        message={detail.request ?? {}}
                      />
                    ),
                  },
                  {
                    key: "response",
                    label: "Response",
                    content: (
                      <BodyPanel
                        taskId={selected.task_id}
                        flow={detail}
                        side="response"
                        message={detail.response ?? {}}
                      />
                    ),
                  },
                ]}
              />
            ) : null}
            <p className={traffic.sheetNote}>
              Downloads read stored bytes; inspecting or downloading never
              sends another request to the target. Only Resend does, and it
              stays inside the task scope.
            </p>
          </div>
        )}
      </Sheet>

      <Sheet
        open={resendOpen}
        onClose={() => setResendOpen(false)}
        title="Resend request"
        description={
          resendResult
            ? "Sent through Dream's request path — scope-checked and recorded as new traffic."
            : "Edit the saved request and send it again through Dream's request path — scope-checked and recorded as new traffic."
        }
        wide
      >
        <div className={traffic.hostSheet}>
          {resendResult ? (
            <>
              <div className={traffic.metaRow}>
                <Tag tone="violet">{resendDraft.method}</Tag>
                <Tag tone={tone(resendResult.status)}>
                  {resendResult.status}
                </Tag>
                <span>
                  {resendResult.body_length.toLocaleString("en-GB")} response
                  bytes
                </span>
                {resendResult.evidence_id != null && (
                  <span>Saved as exchange #{resendResult.evidence_id}</span>
                )}
              </div>
              <p className={traffic.urlFull}>{resendResult.url}</p>
              <div className={traffic.headBlock}>
                <pre className={styles.code}>
                  {Object.entries(resendResult.headers)
                    .map(([name, value]) => `${name}: ${value}`)
                    .join("\n")}
                </pre>
              </div>
              <div className={traffic.bodyBlock}>
                <pre className={styles.code}>{resendResult.body}</pre>
              </div>
              {resendResult.body_length > resendResult.body.length && (
                <p className={traffic.note}>
                  Showing the first{" "}
                  {resendResult.body.length.toLocaleString("en-GB")} characters;
                  the full{" "}
                  {resendResult.body_length.toLocaleString("en-GB")} bytes are
                  saved with exchange #{resendResult.evidence_id ?? "—"}.
                </p>
              )}
              <div className={traffic.hostFooter}>
                <Button
                  onClick={() => {
                    setResendResult(null);
                    setResendError(null);
                  }}
                >
                  Edit and resend again
                </Button>
                <Button onClick={() => setResendOpen(false)}>Done</Button>
              </div>
            </>
          ) : (
            <>
              <ErrorMessage message={resendError} />
              <Field label="Method">
                <Select
                  label="Method"
                  value={resendDraft.method}
                  onValueChange={(value) =>
                    setResendDraft((draft) => ({ ...draft, method: value }))
                  }
                  options={METHODS.map((item) => ({
                    value: item,
                    label: item,
                  }))}
                />
              </Field>
              <Field label="URL">
                <Input
                  value={resendDraft.url}
                  onChange={(event) =>
                    setResendDraft((draft) => ({
                      ...draft,
                      url: event.target.value,
                    }))
                  }
                  placeholder="https://…"
                  maxLength={8000}
                  spellCheck={false}
                />
              </Field>
              <Field
                label="Headers"
                hint='One "Name: value" pair per line; lines starting with // are ignored.'
              >
                <Textarea
                  value={resendDraft.headers}
                  onChange={(event) =>
                    setResendDraft((draft) => ({
                      ...draft,
                      headers: event.target.value,
                    }))
                  }
                  rows={6}
                  spellCheck={false}
                />
              </Field>
              <Field label="Body">
                <Textarea
                  value={resendDraft.body}
                  onChange={(event) =>
                    setResendDraft((draft) => ({
                      ...draft,
                      body: event.target.value,
                    }))
                  }
                  rows={10}
                  spellCheck={false}
                />
              </Field>
              <div className={traffic.hostFooter}>
                <Button
                  onClick={() => setResendOpen(false)}
                  disabled={resendBusy}
                >
                  Cancel
                </Button>
                <Button
                  onClick={() => void sendResend()}
                  disabled={resendBusy || !resendDraft.url.trim()}
                >
                  {resendBusy ? "Sending…" : "Send request"}
                </Button>
              </div>
            </>
          )}
        </div>
      </Sheet>

      <Confirm
        open={deleteRequest !== null}
        onClose={() => {
          if (!deleting) setDeleteRequest(null);
        }}
        title="Remove captured traffic?"
        description={deleteDescription}
        pending={deleting}
        action="Remove"
        onConfirm={() => void confirmDelete()}
      />
    </>
  );
}
