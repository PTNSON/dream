"use client";

import { useEffect, useRef, useState } from "react";
import { Check, Copy, Download, FileText, RefreshCw } from "lucide-react";
import { Button, Empty, ErrorText, MarkdownView, Section, linkButton } from "@/components/ui";
import { taskRequest, useTaskResource } from "@/lib/task-client";

export function TaskReport({ id }: { id: string }) {
  const report = useTaskResource<string>(`/${id}/report?format=summary`, 0);
  const [copied, setCopied] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<{ id: string; state: string } | null>(null);
  const key = useRef<string | null>(null);
  const lock = useRef(false);
  const status = useTaskResource<{ id: string; state: string; error?: string }>(job ? `/${id}/jobs/${job.id}` : null);

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1500);
    return () => window.clearTimeout(timer);
  }, [copied]);

  async function copySummary() {
    if (!report.data) return;
    setError(null);
    try {
      await navigator.clipboard.writeText(report.data);
      setCopied(true);
    } catch {
      // Clipboard API needs a secure context; fall back to a hidden textarea.
      const text = document.createElement("textarea");
      text.value = report.data;
      text.style.cssText = "position:fixed;left:0;top:0;opacity:0";
      document.body.append(text);
      text.select();
      const ok = document.execCommand("copy");
      text.remove();
      if (ok) setCopied(true);
      else setError("Could not copy the report. Use Download summary to save a copy.");
    }
  }
  async function generate() {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    key.current ??= crypto.randomUUID();
    try {
      const result = await taskRequest<{ id: string; state: string }>(`/${id}/report-jobs`, { method: "POST", body: JSON.stringify({ request_key: key.current }) });
      setJob(result);
      key.current = null;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not request a report.");
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  const active = job && ["queued", "running"].includes(status.data?.state ?? job.state);

  return (
    <div className="mx-auto max-w-[1100px] space-y-4">
      <Section
        title="Task report"
        icon={<FileText className="h-4 w-4" />}
        actions={
          <>
            <Button onClick={report.reload} disabled={report.loading}>
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </Button>
            <a className={linkButton()} href={`/api/tasks/${id}/report?format=summary&download=true`}>
              <Download className="h-3.5 w-3.5" /> Download summary
            </a>
            <Button variant="primary" onClick={() => void copySummary()} disabled={!report.data}>
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />} {copied ? "Copied" : "Copy summary"}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <ErrorText message={report.error} />
          <ErrorText message={error} />
          {report.data ? (
            <div tabIndex={0} role="region" aria-label="Report preview" className="max-h-[65vh] overflow-auto rounded-md border border-border bg-muted/30 p-5">
              <MarkdownView value={report.data} />
            </div>
          ) : (
            <Empty title={report.loading || !report.error ? "Loading report…" : "No report available"} />
          )}
        </div>
      </Section>

      <Section title="Detailed report and exports">
        <div className="flex flex-wrap gap-2">
          <a className={linkButton()} href={`/api/tasks/${id}/report?format=md&download=true`}>
            <Download className="h-3.5 w-3.5" /> Full Markdown
          </a>
          <a className={linkButton()} href={`/api/tasks/${id}/report?format=json&download=true`}>
            <Download className="h-3.5 w-3.5" /> Full JSON
          </a>
          <Button loading={pending} disabled={Boolean(active)} onClick={() => void generate()}>
            {active ? "Generating detailed reports…" : "Generate detailed reports"}
          </Button>
        </div>
        <ErrorText message={status.error} />
        {job && (
          <p className="mt-2 text-xs text-muted-foreground" aria-live="polite">
            Report job #{job.id} · {status.data?.state ?? job.state}
            {status.data?.error ? ` · ${status.data.error}` : ""}
          </p>
        )}
      </Section>
    </div>
  );
}
