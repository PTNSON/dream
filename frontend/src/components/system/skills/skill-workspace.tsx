"use client";

import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ArrowLeft, ChevronRight, Eye, FilePlus, FileText, Folder, FolderOpen, FolderPlus, Pencil, RotateCw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button, Confirm, Empty, ErrorText, Textarea } from "@/components/ui";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { SkillCall, SkillDetail } from "@/lib/system-types";
import { formatCallDate, makeTree, stripFrontMatter, type TreeNode } from "@/lib/skill-tree";
import { cn } from "@/lib/utils";
import { useSystem, useUsageStats } from "../system-context";
import { Chip } from "../shared";

type OpenFile = { content: string; revision: string };
type NewEntry = { parent: string; kind: "file" | "directory" };
type Pending = { kind: "delete"; path?: string; folder?: boolean } | { kind: "discard"; next: () => void };

const route = (name: string) => `skills/${encodeURIComponent(name)}`;

export function SkillWorkspace({ name }: { name: string }) {
  const router = useRouter();
  const { data, reload } = useSystem();
  const { stats, reload: reloadStats } = useUsageStats();
  const skill = data!.skills.find((s) => s.name === name);
  const [detail, setDetail] = useState<SkillDetail | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [path, setPath] = useState("SKILL.md");
  const [file, setFile] = useState<OpenFile | null>(null);
  const [draft, setDraft] = useState("");
  const [fileError, setFileError] = useState<string | null>(null);
  const [fileVersion, setFileVersion] = useState(0);
  const [preview, setPreview] = useState(true);
  const [expanded, setExpanded] = useState(new Set<string>());
  const [creating, setCreating] = useState<NewEntry | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const dirty = file !== null && draft !== file.content;

  const loadDetail = useCallback(async () => {
    try {
      setDetail(await systemRequest<SkillDetail>(route(name)));
      setDetailError(null);
    } catch (e) {
      setDetailError((e as Error).message);
    }
  }, [name]);
  useEffect(() => {
    void loadDetail();
  }, [loadDetail]);

  useEffect(() => {
    setFile(null);
    setFileError(null);
    const controller = new AbortController();
    systemRequest<OpenFile>(`${route(name)}/file?path=${encodeURIComponent(path)}`, { signal: controller.signal })
      .then((f) => {
        setFile(f);
        setDraft(f.content);
      })
      .catch((e) => !controller.signal.aborted && setFileError(e.message));
    return () => controller.abort();
  }, [name, path, fileVersion]);

  // Warn before leaving the page with unsaved edits.
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const guard = (next: () => void) => (dirty ? setPending({ kind: "discard", next }) : next());
  const open = (next: string) => {
    if (next === path) return;
    guard(() => {
      setPath(next);
      setPreview(next.toLowerCase().endsWith(".md"));
      const parts = next.split("/").slice(0, -1);
      setExpanded((s) => new Set([...s, ...parts.map((_, i) => parts.slice(0, i + 1).join("/"))]));
    });
  };

  async function save() {
    if (!file || !dirty || busy) return;
    setBusy(true);
    try {
      const saved = await putSystem<{ revision: string }>(`${route(name)}/file`, { path, content: draft, revision: file.revision });
      setFile({ content: draft, revision: saved.revision });
      await Promise.all([loadDetail(), path === "SKILL.md" ? reload() : null]);
      toast.success("File saved");
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function createEntry(entry: NewEntry, label: string) {
    const target = entry.parent ? `${entry.parent}/${label}` : label;
    await systemRequest(`${route(name)}/${entry.kind}`, { method: "POST", body: JSON.stringify({ path: target }) });
    setCreating(null);
    await loadDetail();
    toast.success(entry.kind === "file" ? "File created" : "Folder created");
    if (entry.kind === "file") open(target);
    else setExpanded((s) => new Set([...s, target]));
  }
  async function confirmDelete(p: Extract<Pending, { kind: "delete" }>) {
    setBusy(true);
    try {
      if (!p.path) {
        await systemRequest(route(name), { method: "DELETE" });
        toast.success("Skill deleted");
        await reload();
        router.push("/system/skills");
        return;
      }
      await systemRequest(`${route(name)}/file?path=${encodeURIComponent(p.path)}`, { method: "DELETE" });
      toast.success(p.folder ? "Folder deleted" : "File deleted");
      if (path === p.path || path.startsWith(`${p.path}/`)) {
        setFile(null);
        setDraft("");
        setPath("SKILL.md");
      }
      await loadDetail();
      setPending(null);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!skill)
    return (
      <div className="mx-auto max-w-xl space-y-3 px-6 py-16 text-center">
        <Empty title="Skill not found">It may have been deleted or renamed.</Empty>
        <Link href="/system/skills" className="text-sm text-brand hover:underline">
          Back to Skills
        </Link>
      </div>
    );

  const files = detail?.files.filter((f) => f.kind === "file").map((f) => f.path) ?? [];
  const markdown = path.toLowerCase().endsWith(".md");
  const usage = stats?.skills.find((s) => s.skill_name === name);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex flex-wrap items-start gap-3 border-b border-border bg-card px-6 py-4">
        <Link href="/system/skills" aria-label="All skills" className="mt-0.5 inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground hover:bg-accent">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <code className="text-lg font-semibold">{skill.name}</code>
            {detail?.license && <Chip>License · {detail.license}</Chip>}
            {detail?.compatibility && <Chip>{detail.compatibility}</Chip>}
          </div>
          <p className="mt-0.5 text-sm text-muted-foreground">{skill.description || "No description"}</p>
        </div>
        <Button variant="danger-outline" disabled={busy} onClick={() => setPending({ kind: "delete" })}>
          <Trash2 className="h-3.5 w-3.5" /> Delete skill
        </Button>
      </header>

      <div className="flex min-h-0 flex-1">
        {/* Files */}
        <aside className="flex w-44 shrink-0 flex-col border-r border-border bg-muted/40">
          <div className="flex items-center justify-between px-3 py-2">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Files</span>
            <div className="flex">
              <IconButton label="New file" disabled={busy} onClick={() => setCreating({ parent: "", kind: "file" })}>
                <FilePlus className="h-3.5 w-3.5" />
              </IconButton>
              <IconButton label="New folder" disabled={busy} onClick={() => setCreating({ parent: "", kind: "directory" })}>
                <FolderPlus className="h-3.5 w-3.5" />
              </IconButton>
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-1.5 pb-3">
            <ErrorText message={detailError} />
            {detail ? (
              <Tree
                nodes={makeTree(detail.files)}
                depth={0}
                parent=""
                selected={path}
                expanded={expanded}
                creating={creating}
                busy={busy}
                onOpen={open}
                onToggle={(p) => setExpanded((s) => (s.has(p) ? new Set([...s].filter((x) => x !== p)) : new Set([...s, p])))}
                onNew={setCreating}
                onDelete={(p, folder) => setPending({ kind: "delete", path: p, folder })}
                onCreate={createEntry}
                onCancel={() => setCreating(null)}
              />
            ) : (
              !detailError && <p className="px-2 py-2 text-xs text-muted-foreground">Loading files…</p>
            )}
          </div>
        </aside>

        {/* Editor */}
        <section className="flex min-w-0 flex-1 flex-col">
          <div className="flex items-center gap-2 border-b border-border bg-card px-4 py-2">
            <code className="min-w-0 flex-1 truncate text-xs text-muted-foreground" title={path}>
              {skill.name}/<span className="text-foreground">{path}</span>
            </code>
            {dirty && <span className="text-xs text-amber-700">Unsaved</span>}
            {markdown && file && (
              <div className="inline-flex rounded-md bg-slate-100 p-0.5 text-xs">
                <button onClick={() => setPreview(true)} className={cn("flex items-center gap-1 rounded px-2 py-1", preview && "bg-card shadow-sm")}>
                  <Eye className="h-3 w-3" /> Preview
                </button>
                <button onClick={() => setPreview(false)} className={cn("flex items-center gap-1 rounded px-2 py-1", !preview && "bg-card shadow-sm")}>
                  <Pencil className="h-3 w-3" /> Edit
                </button>
              </div>
            )}
            <IconButton label="Reload file" disabled={busy} onClick={() => guard(() => setFileVersion((n) => n + 1))}>
              <RotateCw className="h-3.5 w-3.5" />
            </IconButton>
            <Button size="sm" variant="primary" disabled={!dirty} loading={busy && dirty} onClick={() => void save()}>
              Save
            </Button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {fileError ? (
              <div className="p-6">
                <ErrorText message={fileError} />
              </div>
            ) : !file ? (
              <p className="p-6 text-sm text-muted-foreground">Loading file…</p>
            ) : preview && markdown ? (
              <article className="prose-dream mx-auto max-w-3xl px-8 py-6">
                <Markdown
                  remarkPlugins={[remarkGfm]}
                  skipHtml
                  components={{
                    img: () => null,
                    // Relative links to files inside the skill open in the editor.
                    a: ({ href, children }) => {
                      if (!href || href.startsWith("#")) return <a href={href}>{children}</a>;
                      try {
                        const url = new URL(href, `https://skill.local/${path.split("/").map(encodeURIComponent).join("/")}`);
                        const target = decodeURIComponent(url.pathname.slice(1));
                        if (url.origin === "https://skill.local")
                          return files.includes(target) ? (
                            <button type="button" className="text-brand underline" onClick={() => open(target)}>
                              {children}
                            </button>
                          ) : (
                            <span>{children}</span>
                          );
                      } catch {
                        return <span>{children}</span>;
                      }
                      return (
                        <a href={href} target="_blank" rel="noopener noreferrer">
                          {children}
                        </a>
                      );
                    },
                  }}
                >
                  {path === "SKILL.md" ? stripFrontMatter(draft) : draft}
                </Markdown>
              </article>
            ) : (
              <Textarea
                aria-label={`Edit ${path}`}
                className="h-full min-h-[480px] w-full resize-none rounded-none border-0 bg-slate-50 px-6 py-4 font-mono text-[12.5px] leading-relaxed focus:ring-0"
                value={draft}
                spellCheck={false}
                disabled={busy}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
                    e.preventDefault();
                    void save();
                  }
                }}
              />
            )}
          </div>
        </section>

        {/* Usage */}
        <aside className="w-72 shrink-0 space-y-6 overflow-y-auto border-l border-border bg-card px-5 py-5">

          <Usage name={name} usage={usage} onRefresh={reloadStats} />
        </aside>
      </div>

      <Confirm
        open={Boolean(pending)}
        onOpenChange={(v) => !v && setPending(null)}
        pending={busy}
        title={
          pending?.kind === "discard" ? "Discard unsaved changes?" : pending?.path ? `Delete ${pending.path}?` : `Delete skill ${name}?`
        }
        description={
          pending?.kind === "discard"
            ? "Changes to the open file will be lost."
            : pending?.path
              ? pending.folder
                ? "This removes the folder and every file inside it."
                : "This permanently removes the file."
              : "This removes the skill, all its files and its agent assignments."
        }
        confirmLabel={pending?.kind === "discard" ? "Discard" : "Delete"}
        onConfirm={() => {
          if (pending?.kind === "discard") {
            const next = pending.next;
            setPending(null);
            setFile(null);
            next();
          } else if (pending) void confirmDelete(pending);
        }}
      />
    </div>
  );
}

function Panel({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section>
      <div className="mb-2 flex items-baseline justify-between">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{title}</h3>
        {hint && <span className="text-[11px] text-muted-foreground">{hint}</span>}
      </div>
      {children}
    </section>
  );
}

function IconButton({ label, children, ...props }: { label: string; children: ReactNode; disabled?: boolean; onClick: () => void }) {
  return (
    <button type="button" aria-label={label} title={label} className="rounded p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-40" {...props}>
      {children}
    </button>
  );
}

function Usage({ name, usage, onRefresh }: { name: string; usage?: { calls: number; tasks: number; last_call: string | null; callers: string[] }; onRefresh: () => Promise<void> }) {
  const [calls, setCalls] = useState<SkillCall[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    systemRequest<{ calls: SkillCall[] }>(`${route(name)}/usage`, { signal: controller.signal })
      .then((r) => setCalls(r.calls))
      .catch((e) => !controller.signal.aborted && setError(e.message));
    return () => controller.abort();
  }, [name]);
  return (
    <Panel title="Usage">
      <div className="grid grid-cols-2 gap-2 text-center">
        {[
          ["Calls", usage?.calls ?? 0],
          ["Tasks", usage?.tasks ?? 0],
        ].map(([label, value]) => (
          <div key={label as string} className="rounded-md bg-muted px-1 py-2">
            <div className="text-sm font-semibold tabular-nums">{value}</div>
            <div className="text-[10px] text-muted-foreground">{label}</div>
          </div>
        ))}
        {/* Full width so the date is never cut off. */}
        <div className="col-span-2 flex items-center justify-between rounded-md bg-muted px-3 py-2">
          <span className="text-[10px] text-muted-foreground">Last called</span>
          <span className="text-sm font-semibold tabular-nums">{usage?.last_call ? new Date(usage.last_call).toLocaleString() : "—"}</span>
        </div>
      </div>
      {!!usage?.callers.length && (
        <div className="mt-2 flex flex-wrap gap-1">
          {usage.callers.map((c) => (
            <Chip key={c}>{c}</Chip>
          ))}
        </div>
      )}
      <ErrorText message={error} />
      <div className="mt-3 space-y-1">
        {calls === null && !error && <p className="text-xs text-muted-foreground">Loading calls…</p>}
        {calls?.length === 0 && <p className="text-xs text-muted-foreground">No call records yet.</p>}
        {calls?.slice(0, 30).map((c, i) => (
          <div key={i} className="flex items-center justify-between gap-2 text-[11px]">
            <span className="text-muted-foreground">{formatCallDate(c.created_at)}</span>
            <span className="truncate">{c.agent_key}</span>
            <span className="text-muted-foreground">{c.exploration_id ? `#${c.exploration_id}` : "—"}</span>
          </div>
        ))}
        {!!calls?.length && (
          <button className="pt-1 text-[11px] text-brand hover:underline" onClick={() => void onRefresh()}>
            Refresh totals
          </button>
        )}
      </div>
    </Panel>
  );
}

function Tree({
  nodes, depth, parent, selected, expanded, creating, busy, onOpen, onToggle, onNew, onDelete, onCreate, onCancel,
}: {
  nodes: TreeNode[];
  depth: number;
  parent: string;
  selected: string;
  expanded: Set<string>;
  creating: NewEntry | null;
  busy: boolean;
  onOpen: (path: string) => void;
  onToggle: (path: string) => void;
  onNew: (entry: NewEntry) => void;
  onDelete: (path: string, folder: boolean) => void;
  onCreate: (entry: NewEntry, label: string) => Promise<void>;
  onCancel: () => void;
}) {
  const indent = { paddingLeft: 6 + depth * 14 };
  return (
    <ul>
      {nodes.map((n) => {
        const isOpen = expanded.has(n.path);
        return (
          <li key={n.path}>
            <div className={cn("group flex items-center rounded-md", !n.folder && selected === n.path ? "bg-brand-subtle text-brand" : "hover:bg-accent")}>
              <button
                type="button"
                disabled={busy}
                title={n.path}
                style={indent}
                onClick={() => (n.folder ? onToggle(n.path) : onOpen(n.path))}
                className="flex min-w-0 flex-1 items-center gap-1.5 py-1 pr-1 text-left text-[13px]"
              >
                {n.folder ? <ChevronRight className={cn("h-3 w-3 shrink-0 transition-transform", isOpen && "rotate-90")} /> : <span className="w-3" />}
                {n.folder ? (
                  isOpen ? <FolderOpen className="h-3.5 w-3.5 shrink-0 text-amber-500" /> : <Folder className="h-3.5 w-3.5 shrink-0 text-amber-500" />
                ) : (
                  <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                )}
                <span className="truncate">{n.label}</span>
              </button>
              <span className="hidden shrink-0 pr-1 group-hover:flex">
                {n.folder && (
                  <>
                    <IconButton label={`New file in ${n.path}`} disabled={busy} onClick={() => onNew({ parent: n.path, kind: "file" })}>
                      <FilePlus className="h-3 w-3" />
                    </IconButton>
                    <IconButton label={`New folder in ${n.path}`} disabled={busy} onClick={() => onNew({ parent: n.path, kind: "directory" })}>
                      <FolderPlus className="h-3 w-3" />
                    </IconButton>
                  </>
                )}
                {n.path !== "SKILL.md" && (
                  <IconButton label={`Delete ${n.path}`} disabled={busy} onClick={() => onDelete(n.path, n.folder)}>
                    <Trash2 className="h-3 w-3" />
                  </IconButton>
                )}
              </span>
            </div>
            {n.folder && isOpen && (
              <Tree
                nodes={n.children}
                depth={depth + 1}
                parent={n.path}
                selected={selected}
                expanded={expanded}
                creating={creating}
                busy={busy}
                onOpen={onOpen}
                onToggle={onToggle}
                onNew={onNew}
                onDelete={onDelete}
                onCreate={onCreate}
                onCancel={onCancel}
              />
            )}
          </li>
        );
      })}
      {creating?.parent === parent && <NewEntryRow entry={creating} depth={depth} busy={busy} onCreate={onCreate} onCancel={onCancel} />}
    </ul>
  );
}

function NewEntryRow({ entry, depth, busy, onCreate, onCancel }: { entry: NewEntry; depth: number; busy: boolean; onCreate: (e: NewEntry, label: string) => Promise<void>; onCancel: () => void }) {
  const [label, setLabel] = useState("");
  const [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    const value = label.trim();
    if (!value) return;
    if (value.includes("/") || value.includes("\\")) return setError("Use a single name.");
    try {
      await onCreate(entry, value);
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <li style={{ paddingLeft: 6 + depth * 14 }} className="py-1 pr-1">
      <form onSubmit={(e) => void submit(e)} onKeyDown={(e) => e.key === "Escape" && onCancel()}>
        <input
          autoFocus
          aria-label={entry.kind === "file" ? "New file name" : "New folder name"}
          value={label}
          disabled={busy}
          maxLength={200}
          placeholder={entry.kind === "file" ? "filename.md" : "folder-name"}
          onChange={(e) => setLabel(e.target.value)}
          onBlur={() => !label.trim() && onCancel()}
          className="h-7 w-full rounded border border-brand bg-white px-2 text-xs focus:outline-none"
        />
        {error && <p className="pt-1 text-[11px] text-danger">{error}</p>}
      </form>
    </li>
  );
}
