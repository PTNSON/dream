import type { SkillFile } from "./system-types";

export type TreeNode = { label: string; path: string; folder: boolean; children: TreeNode[] };

/** Flat skill file list → nested tree; folders first, then names A→Z. */
export function makeTree(entries: SkillFile[]): TreeNode[] {
  const root: TreeNode[] = [];
  const folders = new Map<string, TreeNode[]>([["", root]]);
  function folder(path: string): TreeNode[] {
    const existing = folders.get(path);
    if (existing) return existing;
    const split = path.lastIndexOf("/");
    const children: TreeNode[] = [];
    folder(split < 0 ? "" : path.slice(0, split)).push({ label: path.slice(split + 1), path, folder: true, children });
    folders.set(path, children);
    return children;
  }
  for (const { path, kind } of entries) {
    if (kind === "directory") folder(path);
    else {
      const split = path.lastIndexOf("/");
      folder(split < 0 ? "" : path.slice(0, split)).push({ label: path.slice(split + 1), path, folder: false, children: [] });
    }
  }
  for (const nodes of folders.values())
    nodes.sort((a, b) => Number(b.folder) - Number(a.folder) || a.label.localeCompare(b.label, undefined, { sensitivity: "base" }));
  return root;
}

/** Strip the YAML front matter from SKILL.md for preview. */
export const stripFrontMatter = (content: string) => content.replace(/^﻿?\s*---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/, "");

export const formatCallDate = (date: string | null | undefined) =>
  date ? new Date(date).toLocaleString([], { month: "2-digit", day: "2-digit", hour: "numeric", minute: "2-digit" }) : "—";
