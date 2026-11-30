"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Check, CheckCircle2, Copy, Download, FileText, Loader2, RefreshCw, XCircle } from "lucide-react";
import { Button, Empty, ErrorText, MarkdownView, Section, linkButton } from "@/components/ui";
import { taskRequest, useTaskResource } from "@/lib/task-client";

type ReportJob = {
  id: string;
  kind: string;
  state: string;
  error?: string | null;
  finished_at?: string | null;
  result?: { total?: number; saved_findings?: string[]; failed_findings?: string[] } | null;
};

const ACTIVE_STATES = ["queued", "running"];
const TERMINAL_STATES = ["completed", "failed", "interrupted", "cancelled"];

function progressText(job: ReportJob): string {
  const result = job.result;
  if (!result || typeof result.total !== "number") return "";
  const saved = Array.isArray(result.saved_findings) ? result.saved_findings.length : 0;
  const failed = Array.isArray(result.failed_findings) ? result.failed_findings.length : 0;
  return ` · ${saved}/${result.total} saved${failed ? `, ${failed} failed` : ""}`;
}

export function TaskReport({ id }: { id: string }) {
  const report = useTaskResource<string>(`/${id}/report?format=summary`, 0);
  const [copied, setCopied] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A job created locally by the Generate button; merged with the polled list so
  // the status shows instantly instead of waiting for the next poll.
  const [localJob, setLocalJob] = useState<ReportJob | null>(null);
  const key = useRef<string | null>(null);
  const lock = useRef(false);

  // Poll every report/retest job for this task so the report status survives tab
  // switches: whatever the last report run was, it is reconstructed on mount.
  const jobs = useTaskResource<{ jobs: ReportJob[] }>(`/${id}/jobs`, 5000);
  const latestFromServer = useMemo<ReportJob | null>(() => {
    const rows = jobs.data?.jobs ?? [];
    for (let i = rows.length - 1; i >= 0; i--) if (rows[i].kind === "report_task") return rows[i];
    return null;
  }, [jobs.data]);

  // Highest-id wins; on a tie the freshly polled server copy beats the local one.
  const job = useMemo<ReportJob | null>(() => {
    const candidates = [localJob, latestFromServer].filter(Boolean) as ReportJob[];
    if (!candidates.length) return null;
    return candidates.reduce((best, next) => (Number(next.id) >= Number(best.id) ? next : best));
  }, [localJob, latestFromServer]);

  const active = Boolean(job && ACTIVE_STATES.includes(job.state));

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1500);
    return () => window.clearTimeout(timer);
  }, [copied]);

  // When a run finishes, refresh the summary preview so it reflects the new reports.
  const lastState = useRef<string | null>(null);
  useEffect(() => {
    const state = job?.state ?? null;
    if (state && state !== lastState.current) {
      if (lastState.current && ACTIVE_STATES.includes(lastState.current) && TERMINAL_STATES.includes(state)) {
        report.reload();
      }
      lastState.current = state;
    }
  }, [job?.state, report.reload]);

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
      const result = await taskRequest<ReportJob>(`/${id}/report-jobs`, { method: "POST", body: JSON.stringify({ request_key: key.current }) });
      setLocalJob(result);
      jobs.reload();
      key.current = null;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not request a report.");
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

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
          <Button loading={pending} disabled={pending || active} onClick={() => void generate()}>
            {active ? "Generating detailed reports…" : "Generate detailed reports"}
          </Button>
        </div>
        <ErrorText message={jobs.error} />
        {job && (
          <div className="mt-3 flex items-start gap-3 rounded-md border border-border bg-muted/30 px-3 py-2 text-xs" aria-live="polite">
            {active ? (
              <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin text-muted-foreground" />
            ) : job.state === "completed" ? (
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />
            ) : (
              <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
            )}
            <div className="min-w-0 space-y-0.5">
              <p className="font-medium">
                {active
                  ? "Generating detailed reports…"
                  : job.state === "completed"
                    ? "Detailed reports ready"
                    : `Report run ${job.state}`}
                <span className="font-normal text-muted-foreground">
                  {" "}· job #{job.id}{progressText(job)}
                </span>
              </p>
              {job.error ? <p className="text-amber-600">{job.error}</p> : null}
              {!active && job.state === "completed" ? (
                <p className="text-muted-foreground">The generated reports are ready to download.</p>
              ) : null}
            </div>
            {!active && job.state === "completed" ? (
              <a
                className={`${linkButton()} ml-auto shrink-0`}
                href={`/api/tasks/${id}/report?format=reports&download=true`}
              >
                <Download className="h-3.5 w-3.5" /> Download reports
              </a>
            ) : null}
          </div>
        )}
      </Section>
    </div>
  );
}
