"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Copy, Download, FileDown, Send, X } from "lucide-react";
import { toast } from "sonner";
import { Button, Empty, ErrorText, linkButton } from "@/components/ui";
import { formatBytes, requestHead, responseHead, type Chunk, type Flow, type FlowDetail, type Message } from "@/lib/traffic";
import { cn } from "@/lib/utils";
import { MethodTag, StatusTag, readJson } from "./shared";

/** Inline detail of one exchange: request and response with stored bytes. */
export function FlowPanel({ flow, onClose, onResend, showTask }: { flow: Flow; onClose: () => void; onResend: (d: FlowDetail) => void; showTask: boolean }) {
  const [detail, setDetail] = useState<FlowDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [side, setSide] = useState<"request" | "response">("response");

  useEffect(() => {
    const controller = new AbortController();
    setDetail(null);
    setError(null);
    readJson<FlowDetail>(`/api/tasks/${flow.task_id}/traffic/${flow.id}`, { signal: controller.signal })
      .then(setDetail)
      .catch((e) => !controller.signal.aborted && setError(e.message));
    return () => controller.abort();
  }, [flow.id, flow.task_id]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(flow.url);
      toast.success("URL copied");
    } catch {
      toast.error("Could not copy the URL");
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="space-y-2 border-b border-border px-5 py-4">
        <div className="flex items-center gap-2">
          <MethodTag method={flow.method} />
          <StatusTag status={flow.status} />
          <span className="text-xs text-muted-foreground">{new Date(flow.created_at).toLocaleString()}</span>
          {showTask && (
            <Link href={`/tasks/${flow.task_id}`} className="text-xs text-brand hover:underline">
              Task #{flow.task_id}
            </Link>
          )}
          <span className="flex-1" />
          <Button size="icon" variant="ghost" aria-label="Copy URL" title="Copy URL" onClick={() => void copy()}>
            <Copy className="h-3.5 w-3.5" />
          </Button>
          <Button size="sm" disabled={!detail} onClick={() => detail && onResend(detail)} title="Edit this request and send it again (stays inside the task scope)">
            <Send className="h-3.5 w-3.5" /> Resend
          </Button>
          <Button size="icon" variant="ghost" aria-label="Close" onClick={onClose}>
            <X className="h-4 w-4" />
          </Button>
        </div>
        <p className="break-all font-mono text-[12px] leading-relaxed text-foreground/90">{flow.url}</p>
      </div>
      <ErrorText message={error} />
      {detail ? (
        <>
          <div className="flex items-center gap-1 border-b border-border px-5">
            {(["request", "response"] as const).map((s) => (
              <button
                key={s}
                onClick={() => setSide(s)}
                className={cn(
                  "-mb-px border-b-2 px-3 py-2 text-sm capitalize",
                  side === s ? "border-brand font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {s}
              </button>
            ))}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            <BodyPanel key={side} taskId={flow.task_id} flow={detail} side={side} message={(side === "request" ? detail.request : detail.response) ?? {}} />
          </div>
        </>
      ) : (
        !error && <Empty title="Loading saved request and response…" />
      )}
      <p className="border-t border-border px-5 py-2 text-[11px] text-muted-foreground">
        Viewing and downloading read stored bytes only. Only Resend contacts the target, and it stays inside the task scope.
      </p>
    </div>
  );
}

function BodyPanel({ taskId, flow, side, message }: { taskId: string; flow: FlowDetail; side: "request" | "response"; message: Message }) {
  const [chunk, setChunk] = useState<Chunk | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const path = `/api/tasks/${taskId}/traffic/${flow.id}/body?side=${side}`;
  const capture = message.capture;

  async function load(offset: number) {
    setBusy(true);
    try {
      setChunk(await readJson<Chunk>(`${path}&offset=${offset}&length=8192`));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  // Text decoded from a compressed/binary wire body stays readable; raw bytes come as Base64 on request.
  const decoded = capture?.binary && message.body && !message.body.startsWith("[binary body") ? message.body : null;
  const body = chunk ? (capture?.binary ? chunk.base64 : chunk.text) : decoded ? null : message.body || "(empty body)";

  return (
    <div className="space-y-3 px-5 py-4">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        {capture?.binary && <span className="rounded bg-violet-50 px-1.5 py-0.5 text-violet-700">Binary</span>}
        {capture?.preview_only && <span className="rounded bg-blue-50 px-1.5 py-0.5 text-blue-700">Preview</span>}
        {message.body_representation === "decoded" && <span className="rounded bg-amber-50 px-1.5 py-0.5 text-amber-700">Decoded</span>}
        <span className="text-muted-foreground">{capture ? `${formatBytes(capture.bytes)} stored` : "Legacy saved body"}</span>
        <span className="flex-1" />
        <a className={linkButton("ghost", "xs")} href={`${path}&download=true`}>
          <Download className="h-3 w-3" /> Body
        </a>
        <a className={linkButton("ghost", "xs")} href={`${path}&download=true&raw=true`}>
          <FileDown className="h-3 w-3" /> Raw HTTP
        </a>
      </div>
      <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-lg bg-slate-900 px-4 py-3 font-mono text-[12px] leading-relaxed text-slate-100">
        {side === "request" ? requestHead(flow, message) : responseHead(flow, message)}
      </pre>
      {decoded && (
        <>
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Decoded preview</p>
          <pre className="max-h-[50vh] overflow-auto whitespace-pre-wrap break-all rounded-lg border border-border bg-slate-50 px-4 py-3 font-mono text-[12px]">{decoded}</pre>
        </>
      )}
      {body !== null && (
        <pre className="max-h-[55vh] overflow-auto whitespace-pre-wrap break-all rounded-lg border border-border bg-slate-50 px-4 py-3 font-mono text-[12px]">{body}</pre>
      )}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Button size="xs" disabled={busy} onClick={() => void load(0)}>
          {chunk ? "Reload raw bytes" : capture?.binary ? "Read raw bytes" : "Read first 8 KiB"}
        </Button>
        {chunk?.next_offset != null && (
          <Button size="xs" disabled={busy} onClick={() => void load(chunk.next_offset!)}>
            Next 8 KiB
          </Button>
        )}
        {chunk && (
          <span className="font-mono text-muted-foreground">
            bytes {chunk.offset}–{chunk.offset + chunk.bytes} of {chunk.total}
          </span>
        )}
        {busy && <span className="text-muted-foreground">Loading…</span>}
      </div>
      <ErrorText message={error} />
      {capture?.binary && (chunk || !decoded) && <p className="text-[11px] text-muted-foreground">Binary bytes are shown as Base64. Download the body for the original file.</p>}
      {message.body_representation === "decoded" && (
        <p className="text-[11px] text-muted-foreground">The fallback recorder stored a decoded body; download headers were adjusted to match it.</p>
      )}
    </div>
  );
}
