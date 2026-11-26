// Captured HTTP traffic: shapes returned by the backend and small pure helpers.

export type Capture = { bytes: number; binary: boolean; preview_only: boolean; sha256?: string; encoding?: string };
export type Message = {
  body?: string;
  capture?: Capture;
  headers?: Record<string, string>;
  header_pairs?: string[][];
  http_version?: string;
  reason?: string;
  body_representation?: string;
};
export type Flow = {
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
export type FlowDetail = { id: string; node_id: string | null; method: string; url: string; status: number | null; created_at: string; request: Message; response: Message };
export type TrafficPage = { traffic: Flow[]; total: number; has_more: boolean };
export type Host = { host: string | null; port: number | null; flows: number; response_bytes: number };
export type Chunk = { text: string; base64: string; offset: number; bytes: number; total: number; next_offset: number | null };
export type ResendResult = { evidence_id: number | null; url: string; status: number; headers: Record<string, string>; body: string; body_length: number };

export const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"];
export const STATUS_CLASSES = ["2xx", "3xx", "4xx", "5xx"];

/** host:port exactly as the backend filter expects (IPv6 bracketed). */
export function exactAuthority(host: string, port: number | null) {
  const value = host.includes(":") ? `[${host}]` : host;
  return port == null ? value : `${value}:${port}`;
}
/** host, with the port only when it is not 80/443. */
export function displayAuthority(host: string | null, port: number | null) {
  if (!host) return "—";
  const value = host.includes(":") ? `[${host}]` : host;
  return port == null || port === 80 || port === 443 ? value : `${value}:${port}`;
}
/** Path + query of a URL; the raw value when it is not absolute. */
export function pathOf(url: string) {
  try {
    const u = new URL(url);
    return `${u.pathname || "/"}${u.search}`;
  } catch {
    return url;
  }
}
export function statusClass(status: number | null) {
  if (status == null) return "none";
  if (status >= 500) return "5xx";
  if (status >= 400) return "4xx";
  if (status >= 300) return "3xx";
  if (status >= 200) return "2xx";
  return "none";
}
export function formatBytes(value: number) {
  if (!value) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const i = Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length - 1);
  const scaled = value / 1024 ** i;
  return `${i === 0 ? scaled : scaled.toFixed(1)} ${units[i]}`;
}
export const mime = (value: string) => (value ? value.split(";")[0].trim() : "");

export const headerPairs = (m: Message): string[][] => m.header_pairs ?? Object.entries(m.headers ?? {});
export const headerText = (m: Message) => headerPairs(m).map(([n, v]) => `${n}: ${v}`).join("\r\n");

export function requestHead(flow: Pick<FlowDetail, "method" | "url">, m: Message) {
  return `${flow.method} ${pathOf(flow.url)} ${m.http_version ?? "HTTP/1.1"}\r\n${headerText(m)}\r\n`;
}
export function responseHead(flow: Pick<FlowDetail, "status">, m: Message) {
  return `${`${m.http_version ?? "HTTP/1.1"} ${flow.status ?? 0} ${m.reason ?? ""}`.trimEnd()}\r\n${headerText(m)}\r\n`;
}

/** "Name: value" lines → pairs; blank lines and // comments are skipped. */
export function parseHeaderLines(text: string): string[][] {
  const pairs: string[][] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("//")) continue;
    const i = line.indexOf(":");
    if (i < 1) throw new Error(`Malformed header line: ${line.length > 60 ? `${line.slice(0, 59)}…` : line}`);
    pairs.push([line.slice(0, i).trim(), line.slice(i + 1).trim()]);
  }
  return pairs;
}
