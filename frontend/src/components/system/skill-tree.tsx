"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import {
  ChevronRight, Check, FilePlus, FileText, Folder, FolderOpen, FolderPlus, Trash2, X,
} from "lucide-react";
import type { SkillFile } from "@/lib/system-types";
import styles from "./skills.module.css";

export type Selection = { name: string; path?: string };
export type NewEntry = { name: string; parent: string; kind: "file" | "directory" };
export type DeleteEntry = { name: string; path?: string; kind: "skill" | "file" | "directory" };
type TreeNode = { label: string; path: string; folder: boolean; children: TreeNode[] };

function makeTree(entries: SkillFile[]) {
  const root: TreeNode[] = [];
  const folders = new Map<string, TreeNode[]>([["", root]]);
  function folder(path: string): TreeNode[] {
    const existing = folders.get(path);
    if (existing) return existing;
    const split = path.lastIndexOf("/");
    const children: TreeNode[] = [];
    folder(split < 0 ? "" : path.slice(0, split)).push({
      label: path.slice(split + 1), path, folder: true, children,
    });
    folders.set(path, children);
    return children;
  }
  for (const { path, kind } of entries) {
    if (kind === "directory") {
      folder(path);
    } else {
      const split = path.lastIndexOf("/");
      folder(split < 0 ? "" : path.slice(0, split)).push({
        label: path.slice(split + 1), path, folder: false, children: [],
      });
    }
  }
  for (const nodes of folders.values()) {
    nodes.sort((a, b) => Number(b.folder) - Number(a.folder)
      || a.label.localeCompare(b.label, undefined, { sensitivity: "base" }));
  }
  return root;
}

export function TreeRow({
  label, icon, depth, selected, expanded, title, onClick, actions, trailing, disabled,
}: {
  label: string;
  icon: ReactNode;
  depth: number;
  selected?: boolean;
  expanded?: boolean;
  title: string;
  onClick: () => void;
  actions: ReactNode;
  trailing?: ReactNode;
  disabled?: boolean;
}) {
  return (
    <div className={styles.treeRow} data-selected={selected} data-root={depth === 0}>
      <button type="button" className={styles.treeLabel}
        style={{ paddingInlineStart: 8 + 14 * Math.min(depth, 8) }}
        aria-current={selected ? "true" : undefined} aria-expanded={expanded}
        title={title} disabled={disabled} onClick={onClick}>
        {expanded === undefined ? <span className={styles.chevronSpace} />
          : <ChevronRight size={14} className={styles.chevron} data-open={expanded} />}
        {icon}
        <span>{label}</span>
        {trailing}
      </button>
      <div className={styles.treeActions}>{actions}</div>
    </div>
  );
}

export function EntryActions({
  kind, label, busy, onCreate, onDelete,
}: {
  kind: DeleteEntry["kind"];
  label: string;
  busy: boolean;
  onCreate: (kind: NewEntry["kind"]) => void;
  onDelete?: () => void;
}) {
  return (
    <>
      {kind !== "file" && <>
        <button type="button" title="New file" aria-label={`New file in ${label}`}
          disabled={busy} onClick={() => onCreate("file")}><FilePlus size={14} /></button>
        <button type="button" title="New folder" aria-label={`New folder in ${label}`}
          disabled={busy} onClick={() => onCreate("directory")}><FolderPlus size={14} /></button>
      </>}
      {onDelete && <button type="button" title={`Delete ${label}`} aria-label={`Delete ${label}`}
        data-danger="true" disabled={busy} onClick={onDelete}><Trash2 size={14} /></button>}
    </>
  );
}

function InlineEntry({
  entry, depth, busy, onSave, onCancel,
}: {
  entry: NewEntry;
  depth: number;
  busy: boolean;
  onSave: (entry: NewEntry, label: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [label, setLabel] = useState("");
  const [error, setError] = useState("");
  const folder = entry.kind === "directory";
  async function submit(event: FormEvent) {
    event.preventDefault();
    const name = label.trim();
    if (name.includes("/") || name.includes("\\")) {
      setError("Enter a single file or folder name.");
      return;
    }
    setError("");
    try {
      await onSave(entry, name);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <form className={styles.inlineEntry} style={{ marginInlineStart: 8 + 14 * Math.min(depth, 8) }}
      onSubmit={(event) => void submit(event)} onKeyDown={(event) => {
        if (event.key === "Escape" && !busy) onCancel();
      }}>
      <div>
        {folder ? <Folder size={14} className={styles.folder} /> : <FileText size={14} />}
        <input autoFocus aria-label={folder ? "New folder name" : "New file name"} required
          value={label} disabled={busy} maxLength={200}
          onChange={(event) => setLabel(event.target.value)}
          placeholder={folder ? "folder-name" : "filename.md"} />
        <button type="submit" disabled={busy || !label.trim()} aria-label="Create entry" title="Create entry"><Check size={14} /></button>
        <button type="button" disabled={busy} onClick={onCancel} aria-label="Cancel new entry" title="Cancel"><X size={14} /></button>
      </div>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

export function SkillTree({
  name, files, selected, expanded, creating, busy, onSelect, onToggle,
  onCreate, onDelete, onSave, onCancel,
}: {
  name: string;
  files: SkillFile[];
  selected: Selection | null;
  expanded: Set<string>;
  creating: NewEntry | null;
  busy: boolean;
  onSelect: (selection: Selection) => void;
  onToggle: (key: string) => void;
  onCreate: (entry: NewEntry) => void;
  onDelete: (entry: DeleteEntry) => void;
  onSave: (entry: NewEntry, label: string) => Promise<void>;
  onCancel: () => void;
}) {
  function children(nodes: TreeNode[], parent: string, depth: number) {
    return <>
      {nodes.map((node) => {
        const key = `${name}/${node.path}`;
        const open = expanded.has(key);
        const kind = node.folder ? "directory" : "file";
        return (
          <div key={node.path}>
            <TreeRow label={node.label} title={node.path} depth={depth}
              disabled={busy}
              expanded={node.folder ? open : undefined}
              selected={!node.folder && selected?.name === name && selected.path === node.path}
              icon={node.folder ? (open ? <FolderOpen size={14} className={styles.folder} />
                : <Folder size={14} className={styles.folder} />) : <FileText size={14} />}
              onClick={() => node.folder ? onToggle(key) : onSelect({ name, path: node.path })}
              actions={<EntryActions kind={kind} label={node.path} busy={busy}
                onCreate={(type) => onCreate({ name, parent: node.path, kind: type })}
                onDelete={node.path === "SKILL.md" ? undefined : () => onDelete({ name, path: node.path, kind })} />}
            />
            {node.folder && open && children(node.children, node.path, depth + 1)}
          </div>
        );
      })}
      {creating?.name === name && creating.parent === parent && (
        <InlineEntry key={`${parent}/${creating.kind}`} entry={creating} depth={depth}
          busy={busy} onSave={onSave} onCancel={onCancel} />
      )}
    </>;
  }
  return children(makeTree(files), "", 1);
}
