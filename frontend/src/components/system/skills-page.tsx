"use client";

import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import {
  AlertTriangle, Folder, FolderOpen, LayoutList, Plus, Search, Upload,
} from "lucide-react";
import { toast } from "sonner";
import { putSystem, systemRequest, SystemRequestError } from "@/lib/system-client";
import type { SkillDetail } from "@/lib/system-types";
import { useSystem, useUsageStats } from "./system-context";
import { Button, Confirm, ErrorMessage, Input, Refresh, Sheet, Textarea } from "./system-ui";
import {
  formatCallDate, NewSkillForm, SkillDetails, SkillMarkdown, SkillOverview, type NewSkill,
} from "./skill-panels";
import { EntryActions, SkillTree, TreeRow, type DeleteEntry, type NewEntry, type Selection } from "./skill-tree";
import styles from "./skills.module.css";

type PackageState = { detail?: SkillDetail; error?: string; loading: boolean };
type OpenFile = { content: string; revision: string };
type Confirmation =
  | { kind: "delete"; entry: DeleteEntry }
  | { kind: "overwrite"; file: File; message: string }
  | { kind: "discard"; next: () => void };

function skillRoute(name: string) {
  return `skills/${encodeURIComponent(name)}`;
}

function usePackages() {
  const [packages, setPackages] = useState<Record<string, PackageState>>({});
  const requests = useRef(new Map<string, AbortController>());
  useEffect(() => {
    const pending = requests.current;
    return () => pending.forEach((controller) => controller.abort());
  }, []);

  const load = useCallback(async (name: string) => {
    requests.current.get(name)?.abort();
    const controller = new AbortController();
    requests.current.set(name, controller);
    setPackages((previous) => ({
      ...previous, [name]: { detail: previous[name]?.detail, loading: true },
    }));
    try {
      const detail = await systemRequest<SkillDetail>(skillRoute(name), { signal: controller.signal });
      if (!controller.signal.aborted)
        setPackages((previous) => ({ ...previous, [name]: { detail, loading: false } }));
    } catch (e) {
      if (!controller.signal.aborted)
        setPackages((previous) => ({
          ...previous, [name]: { ...previous[name], error: (e as Error).message, loading: false },
        }));
    } finally {
      if (requests.current.get(name) === controller) requests.current.delete(name);
    }
  }, []);
  const forget = (name: string) => {
    requests.current.get(name)?.abort();
    setPackages((previous) => {
      const next = { ...previous };
      delete next[name];
      return next;
    });
  };
  return { packages, load, forget };
}

export function SkillsPage() {
  const { data, loading, reload } = useSystem();
  const { stats, error: statsError, reload: reloadStats } = useUsageStats();
  const { packages, load: loadPackage, forget: forgetPackage } = usePackages();
  const { skills, agents, mcp } = data!;
  const assignable = agents.filter((agent) => !["goals", "mainagent", "reporter"].includes(agent.role));
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Selection | null>(null);
  const [expanded, setExpanded] = useState(new Set<string>());
  const [newSkillOpen, setNewSkillOpen] = useState(false);
  const [creating, setCreating] = useState<NewEntry | null>(null);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [busy, setBusy] = useState<"save" | "upload" | "create" | "delete" | "entry" | "settings" | null>(null);
  const [file, setFile] = useState<OpenFile | null>(null);
  const [draft, setDraft] = useState("");
  const [fileError, setFileError] = useState<string | null>(null);
  const [preview, setPreview] = useState(false);
  const [fileRefresh, setFileRefresh] = useState(0);
  const [usageRefresh, setUsageRefresh] = useState(0);
  const uploadInput = useRef<HTMLInputElement>(null);
  const panel = useRef<HTMLElement>(null);

  const active = skills.find((skill) => skill.name === selected?.name);
  const activePackage = active && packages[active.name];
  const activeName = active?.name;
  const activePath = activeName ? selected?.path : undefined;
  const dirty = file !== null && draft !== file.content;
  const usage = new Map(stats?.skills.map((item) => [item.skill_name, item]));
  const installed = new Set(skills.map(({ name }) => name));
  const unmatched = (stats?.skills ?? []).filter((item) => !installed.has(item.skill_name))
    .sort((a, b) => b.calls - a.calls);
  const filter = query.trim().toLowerCase();
  const filtered = skills.filter((skill) => `${skill.name} ${skill.description}`.toLowerCase().includes(filter));

  useEffect(() => {
    setFile(null);
    setDraft("");
    setFileError(null);
    if (!activeName || !activePath) return;
    const controller = new AbortController();
    systemRequest<OpenFile>(`${skillRoute(activeName)}/file?path=${encodeURIComponent(activePath)}`, {
      signal: controller.signal,
    }).then((result) => {
      if (controller.signal.aborted) return;
      setFile(result);
      setDraft(result.content);
    }).catch((e) => {
      if (!controller.signal.aborted) setFileError(e.message);
    });
    return () => controller.abort();
  }, [activeName, activePath, fileRefresh]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  function afterDiscard(next: () => void) {
    if (dirty) setConfirmation({ kind: "discard", next });
    else next();
  }

  function expand(name: string, path = "") {
    setExpanded((previous) => {
      const next = new Set(previous).add(name);
      let key = name;
      for (const part of path.split("/").filter(Boolean)) {
        key += `/${part}`;
        next.add(key);
      }
      return next;
    });
  }

  function ensurePackage(name: string) {
    if (!packages[name]?.detail && !packages[name]?.loading) void loadPackage(name);
  }

  function select(next: Selection | null) {
    if (next?.name === selected?.name && next?.path === selected?.path) return;
    setFile(null);
    setDraft("");
    setFileError(null);
    setPreview(false);
    setSelected(next);
    panel.current?.scrollTo(0, 0);
    if (next) ensurePackage(next.name);
  }

  function open(next: Selection | null, expandParents = true) {
    if (busy || (next?.name === selected?.name && next?.path === selected?.path)) return;
    afterDiscard(() => {
      if (next && expandParents) expand(next.name, next.path?.split("/").slice(0, -1).join("/"));
      select(next);
    });
  }

  function toggle(key: string) {
    setExpanded((previous) => {
      const next = new Set(previous);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  function selectRoot(name: string) {
    if (busy) return;
    const show = () => {
      if (creating?.name === name && expanded.has(name)) setCreating(null);
      toggle(name);
      select({ name });
    };
    if (selected?.name === name && selected.path === undefined) show();
    else afterDiscard(show);
  }

  function startEntry(entry: NewEntry) {
    const start = () => {
      expand(entry.name, entry.parent);
      ensurePackage(entry.name);
      setCreating(entry);
      if (entry.kind === "file" && dirty) select({ name: entry.name });
    };
    if (entry.kind === "file") afterDiscard(start);
    else start();
  }

  async function saveEntry(entry: NewEntry, label: string) {
    setBusy("entry");
    const path = entry.parent ? `${entry.parent}/${label}` : label;
    try {
      await systemRequest(`${skillRoute(entry.name)}/${entry.kind}`, {
        method: "POST", body: JSON.stringify({ path }),
      });
      setCreating(null);
      void loadPackage(entry.name);
      if (entry.kind === "file") {
        const show = () => select({ name: entry.name, path });
        afterDiscard(show);
      } else {
        expand(entry.name, path);
      }
      toast.success(entry.kind === "file" ? "File created" : "Folder created");
    } finally {
      setBusy(null);
    }
  }

  async function saveFile() {
    if (!activeName || !activePath || !file || !dirty || busy) return;
    setBusy("save");
    try {
      const saved = await putSystem<{ revision: string }>(`${skillRoute(activeName)}/file`, {
        path: activePath, content: draft, revision: file.revision,
      });
      setFile({ content: draft, revision: saved.revision });
      await Promise.all([loadPackage(activeName), activePath === "SKILL.md" ? reload() : null]);
      toast.success("File saved");
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const setVisibility = (name: string, agent_key: string, visible: boolean) =>
    putSystem(`${skillRoute(name)}/visibility`, { agent_key, visible });

  async function createSkill(form: NewSkill, visibility: string[]) {
    setBusy("create");
    try {
      const { name } = await systemRequest<{ name: string }>("skills", {
        method: "POST", body: JSON.stringify(form),
      });
      const assignments = await Promise.allSettled(visibility.map((key) => setVisibility(name, key, true)));
      const failed = visibility.filter((_, i) => assignments[i].status === "rejected");
      if (failed.length) toast.error(`Skill created. Could not assign ${failed.join(", ")}.`);
      else toast.success("Skill created");
      setNewSkillOpen(false);
      setQuery("");
      expand(name);
      select({ name });
      await reload();
    } finally {
      setBusy(null);
    }
  }

  async function uploadZip(archive: File, overwrite = false) {
    setBusy("upload");
    const search = new URLSearchParams({ filename: archive.name.replace(/\.zip$/i, "") });
    if (overwrite) search.set("overwrite", "true");
    try {
      const result = await systemRequest<{ name: string; files: number }>(`skills/upload?${search}`, {
        method: "POST", headers: { "Content-Type": "application/zip" }, body: archive,
      });
      setQuery("");
      expand(result.name);
      select({ name: result.name });
      await Promise.all([reload(), loadPackage(result.name), reloadStats()]);
      toast.success(`Installed ${result.name} (${result.files} files)`);
    } catch (e) {
      if (!overwrite && e instanceof SystemRequestError && e.status === 409)
        setConfirmation({ kind: "overwrite", file: archive, message: e.message });
      else toast.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  function onUpload(event: ChangeEvent<HTMLInputElement>) {
    const archive = event.target.files?.[0];
    event.target.value = "";
    if (!archive) return;
    if (!archive.name.toLowerCase().endsWith(".zip")) {
      toast.error("Choose a .zip archive.");
      return;
    }
    if (archive.size > 10 * 1024 * 1024) {
      toast.error("Archive exceeds 10 MiB.");
      return;
    }
    afterDiscard(() => {
      if (dirty) select(null);
      void uploadZip(archive);
    });
  }

  function askDelete(entry: DeleteEntry) {
    setConfirmation({ kind: "delete", entry });
  }

  async function deleteEntry(entry: DeleteEntry) {
    setBusy("delete");
    const route = entry.path
      ? `${skillRoute(entry.name)}/file?path=${encodeURIComponent(entry.path)}`
      : skillRoute(entry.name);
    try {
      await systemRequest(route, { method: "DELETE" });
      if (selected?.name === entry.name) {
        if (!entry.path) select(null);
        else if (selected.path === entry.path || selected.path?.startsWith(`${entry.path}/`))
          select({ name: entry.name });
      }
      if (entry.path) await loadPackage(entry.name);
      else {
        forgetPackage(entry.name);
        setExpanded((previous) => new Set([...previous].filter((key) =>
          key !== entry.name && !key.startsWith(`${entry.name}/`),
        )));
        await reload();
      }
      if (creating?.name === entry.name &&
          (!entry.path || creating.parent === entry.path || creating.parent.startsWith(`${entry.path}/`)))
        setCreating(null);
      toast.success(`${entry.kind === "directory" ? "Folder" : entry.kind === "file" ? "File" : "Skill"} deleted`);
      setConfirmation(null);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function updateSettings(update: () => Promise<unknown>, refresh: () => Promise<void>) {
    setBusy("settings");
    try {
      await update();
      await refresh();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  function refresh() {
    void reload();
    void reloadStats();
    setUsageRefresh((n) => n + 1);
    for (const name of Object.keys(packages)) {
      if (installed.has(name) && (expanded.has(name) || selected?.name === name)) void loadPackage(name);
    }
  }

  function confirm() {
    if (confirmation?.kind === "delete") void deleteEntry(confirmation.entry);
    if (confirmation?.kind === "overwrite") {
      setConfirmation(null);
      void uploadZip(confirmation.file, true);
    }
    if (confirmation?.kind === "discard") {
      setConfirmation(null);
      confirmation.next();
    }
  }

  const deleting = confirmation?.kind === "delete" ? confirmation.entry : undefined;
  const deletesDraft = dirty && deleting?.name === activeName &&
    (!deleting?.path || activePath === deleting.path || activePath?.startsWith(`${deleting.path}/`));
  const deleteDescription = deleting?.kind === "skill"
    ? "This removes the skill and all its files and agent assignments."
    : deleting?.kind === "directory"
      ? "This removes the folder and all files inside it."
      : "This permanently removes the file.";
  const markdown = !!activePath?.toLowerCase().endsWith(".md");

  return (
    <div className={styles.workspace}>
      <header className={styles.heading}>
        <div>
          <h1>Skills</h1>
          <p>Skill library · Files and per-agent visibility</p>
        </div>
        <div className={styles.headerActions}>
          {!!unmatched.length && (
            <details className={styles.unmatched}>
              <summary><AlertTriangle size={14} />{unmatched.length} missing {unmatched.length === 1 ? "skill" : "skills"}</summary>
              <div>
                <p className={styles.muted}>Previously called skills no longer installed.</p>
                {unmatched.map((item) => <div className={styles.recentRow} key={item.skill_name}>
                  <code title={item.skill_name}>{item.skill_name}</code>
                  <span>{item.calls} calls</span>
                  <time dateTime={item.last_call ?? undefined}>{formatCallDate(item.last_call)}</time>
                </div>)}
              </div>
            </details>
          )}
          <Refresh busy={loading || busy !== null} onClick={refresh} />
        </div>
      </header>
      <div className={styles.split}>
        <aside className={styles.library} aria-label="Skill library">
          <div className={styles.libraryTools}>
            <Button className={styles.smallButton} disabled={!!busy}
              onClick={() => afterDiscard(() => {
                if (dirty) select(null);
                setNewSkillOpen(true);
              })}><Plus size={15} /> New skill</Button>
            <Button className={styles.smallButton} disabled={!!busy} title="Upload a ZIP archive containing SKILL.md"
              onClick={() => uploadInput.current?.click()}>
              <Upload size={14} /> {busy === "upload" ? "Uploading…" : "Upload archive"}
            </Button>
            <input ref={uploadInput} type="file" accept=".zip,application/zip" hidden onChange={onUpload} />
            <div className={styles.search}>
              <Search size={14} aria-hidden="true" />
              <Input type="search" aria-label="Search skills" placeholder="Search skills…" value={query}
                onChange={(event) => setQuery(event.target.value)} />
            </div>
          </div>
          <nav className={styles.explorer} aria-label="Skills and files">
            <button type="button" className={styles.overviewLink} aria-current={!active ? "page" : undefined}
              disabled={!!busy} onClick={() => open(null)}><LayoutList size={15} /> Overview</button>
            {filtered.map((skill) => {
              const isOpen = expanded.has(skill.name);
              const pkg = packages[skill.name];
              const calls = usage.get(skill.name)?.calls ?? 0;
              return (
                <div key={skill.name}>
                  <TreeRow label={skill.name} title={skill.description || skill.name} depth={0}
                    disabled={!!busy}
                    selected={activeName === skill.name && !activePath} expanded={isOpen}
                    icon={isOpen ? <FolderOpen size={15} className={styles.packageIcon} />
                      : <Folder size={15} className={styles.packageIcon} />}
                    onClick={() => selectRoot(skill.name)}
                    trailing={calls > 0 && <small className={styles.callCount} title={`${calls} calls`}>{calls}</small>}
                    actions={<EntryActions kind="skill" label={skill.name} busy={!!busy}
                      onCreate={(kind) => startEntry({ name: skill.name, parent: "", kind })}
                      onDelete={() => askDelete({ name: skill.name, kind: "skill" })} />}
                  />
                  {isOpen && <>
                    {pkg?.loading && !pkg.detail && <p className={styles.treeMessage} role="status">Loading files…</p>}
                    {pkg?.error && <button type="button" className={styles.treeMessage}
                      title={pkg.error} onClick={() => void loadPackage(skill.name)}>Couldn’t load files. Retry</button>}
                    <SkillTree name={skill.name} files={pkg?.detail?.files ?? []} selected={selected}
                      expanded={expanded} creating={creating} busy={!!busy}
                      onToggle={toggle} onSelect={open} onCreate={startEntry} onDelete={askDelete}
                      onSave={saveEntry} onCancel={() => setCreating(null)} />
                  </>}
                </div>
              );
            })}
            {!filtered.length && <p className={styles.treeMessage}>{filter ? "No matching skills." : "No skills installed."}</p>}
          </nav>
        </aside>
        <section className={styles.panel} ref={panel} aria-label="Skill workspace">
          {!active && <>
            <ErrorMessage message={statsError} />
            <SkillOverview skills={skills} stats={stats} onOpen={(name) => open({ name })} />
          </>}
          {active && !activePath && (
            <SkillDetails key={active.name} skill={active} detail={activePackage?.detail} agents={assignable}
              servers={mcp} usage={usage.get(active.name)} refreshKey={usageRefresh} busy={!!busy}
              onVisibility={(key, visible) => void updateSettings(() => setVisibility(active.name, key, visible), reload)}
              onMcp={(mcps) => void updateSettings(
                () => putSystem(`${skillRoute(active.name)}/meta`, { mcps }), () => loadPackage(active.name),
              )}
              onOpenFile={() => open({ name: active.name, path: "SKILL.md" })} />
          )}
          {active && activePath && (
            <div className={styles.fileEditor}>
              <header className={styles.fileToolbar}>
                <div className={styles.breadcrumb}>
                  <button type="button" disabled={!!busy} onClick={() => open({ name: active.name })}>{active.name}</button>
                  <span aria-hidden="true">/</span>
                  <code title={activePath}>{activePath}</code>
                </div>
                <div className={styles.fileActions}>
                  {dirty && <span className={styles.unsaved}>Unsaved changes</span>}
                  {markdown && file && <Button className={styles.smallButton} disabled={!!busy} onClick={() => setPreview(!preview)}>
                    {preview ? "Edit" : "Preview"}
                  </Button>}
                  <Button className={styles.smallButton} disabled={!!busy}
                    onClick={() => afterDiscard(() => setFileRefresh((n) => n + 1))}>Reload file</Button>
                  <Button className={styles.smallButton} variant="primary"
                    disabled={!dirty || !!busy} onClick={() => void saveFile()}>
                    {busy === "save" ? "Saving…" : "Save"}
                  </Button>
                </div>
              </header>
              {fileError ? <ErrorMessage message={fileError} />
                : !file ? <p className={styles.muted} role="status">Loading file…</p>
                : preview && markdown ? <div className={styles.preview}>
                  <SkillMarkdown content={draft} path={activePath}
                    files={activePackage?.detail?.files.filter((item) => item.kind === "file").map((item) => item.path) ?? []}
                    onOpen={(path) => open({ name: active.name, path })} />
                </div>
                : <Textarea aria-label={`Edit ${activePath}`} className={styles.source}
                  value={draft} spellCheck={false} disabled={!!busy}
                  onChange={(event) => setDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
                      event.preventDefault();
                      void saveFile();
                    }
                  }} />}
            </div>
          )}
        </section>
      </div>
      <Sheet open={newSkillOpen} onClose={() => setNewSkillOpen(false)} title="New skill"
        description="Create a package with SKILL.md and choose which agents can use it." pending={busy === "create"}>
        {newSkillOpen && <NewSkillForm agents={assignable} servers={mcp} pending={busy === "create"}
          onCancel={() => setNewSkillOpen(false)} onCreate={createSkill} />}
      </Sheet>
      <Confirm open={!!confirmation} onClose={() => setConfirmation(null)} pending={busy === "delete"}
        title={deleting ? `Delete ${deleting.path ?? deleting.name}?`
          : confirmation?.kind === "overwrite" ? "Replace installed skill?" : "Discard unsaved changes?"}
        description={deleting
          ? deleteDescription + (deletesDraft ? " Unsaved changes to the open file will be lost." : "")
          : confirmation?.kind === "overwrite"
            ? `${confirmation.message}. This replaces its files and keeps its agent assignments.`
            : "Changes to the open file will be lost."}
        action={deleting ? "Delete" : confirmation?.kind === "overwrite" ? "Replace skill" : "Discard changes"}
        onConfirm={confirm} />
    </div>
  );
}
