"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import * as Accordion from "@radix-ui/react-accordion";
import { BookOpenTextIcon } from "@phosphor-icons/react/dist/csr/BookOpenText";
import { FileTextIcon } from "@phosphor-icons/react/dist/csr/FileText";
import { FolderIcon } from "@phosphor-icons/react/dist/csr/Folder";
import { CaretDownIcon } from "@phosphor-icons/react/dist/csr/CaretDown";
import { useSystem } from "./system-context";
import { systemRequest } from "@/lib/system-client";
import type { Skill, SkillFile } from "@/lib/system-types";
import {
  PageHeading,
  Refresh,
  Tag,
  Empty,
  Input,
  Sheet,
  ErrorMessage,
  Notice,
} from "./system-ui";
import { Card } from "../ui/card";
import styles from "./system.module.css";
export function SkillsPage() {
  const { data, loading, reload } = useSystem();
  const { skills, agents } = data!;
  const [query, setQuery] = useState(""),
    [selected, setSelected] = useState<Skill | null>(null);
  const filtered = skills.filter((s) =>
    `${s.name} ${s.description}`.toLowerCase().includes(query.toLowerCase()),
  );
  return (
    <>
      <PageHeading
        title="Skill"
        description="Reusable instructions, scripts and references available to your agents."
      >
        <Refresh onClick={() => void reload()} busy={loading} />
      </PageHeading>
      <div className={styles.toolbar}>
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search installed skills…"
          aria-label="Search skills"
          style={{ maxWidth: 300 }}
        />
        <span>{skills.length} installed skills</span>
      </div>
      {filtered.length ? (
        <div className={styles.grid}>
          {filtered.map((skill) => (
            <Card className={styles.card} key={skill.name}>
              <button
                className={styles.cardMain}
                onClick={() => setSelected(skill)}
              >
                <div className={styles.cardTop}>
                  <BookOpenTextIcon size={21} className={styles.cardIcon} />
                  <div className={styles.cardName}>{skill.name}</div>
                </div>
                <p className={styles.cardDescription}>{skill.description}</p>
              </button>
              <footer className={styles.cardFooter}>
                <span className={styles.cardMeta}>
                  {agents
                    .filter((a) => a.skills.includes(skill.name))
                    .map((a) => (
                      <Tag key={a.key}>{a.name}</Tag>
                    ))}
                </span>
                <span className={styles.muted}>View files ↗</span>
              </footer>
            </Card>
          ))}
        </div>
      ) : (
        <Empty title={query ? "No matching skills" : "No skills installed"}>
          Installed SKILL.md packages appear here after the backend loads them.
        </Empty>
      )}
      <div style={{ marginTop: 24 }}>
        <Notice>
          Assign skills in{" "}
          <Link href="/system/agents" className={styles.textButton}>
            Agent settings
          </Link>
          . Skill packages are bundled with Docker; adding or changing package
          files requires a rebuild.
        </Notice>
      </div>
      <Sheet
        open={!!selected}
        onClose={() => setSelected(null)}
        title={selected?.name ?? "Skill"}
        description="Browse the installed instructions, references and bundled scripts."
        wide
      >
        {selected && <SkillViewer key={selected.name} skill={selected} />}
      </Sheet>
    </>
  );
}
type Tree = { name: string; path: string; children?: Tree[] };
function treeOf(files: SkillFile[]): Tree[] {
  const root: Tree[] = [];
  for (const file of files) {
    let nodes = root;
    const parts = file.path.split("/");
    parts.forEach((name, i) => {
      const path = parts.slice(0, i + 1).join("/");
      let node = nodes.find((n) => n.path === path);
      if (!node) {
        node = {
          name,
          path,
          ...(i < parts.length - 1 ? { children: [] } : {}),
        };
        nodes.push(node);
      }
      if (node.children) nodes = node.children;
    });
  }
  return root.sort(
    (a, b) =>
      Number(b.name === "SKILL.md") - Number(a.name === "SKILL.md") ||
      Number(!!b.children) - Number(!!a.children) ||
      a.name.localeCompare(b.name),
  );
}
function FileTree({
  nodes,
  selected,
  onSelect,
}: {
  nodes: Tree[];
  selected: string;
  onSelect: (p: string) => void;
}) {
  return (
    <>
      {nodes.map((node) =>
        node.children ? (
          <Accordion.Root
            key={node.path}
            type="single"
            defaultValue={node.path}
            collapsible
            className={styles.treeFolder}
          >
            <Accordion.Item value={node.path}>
              <Accordion.Header>
                <Accordion.Trigger>
                  <FolderIcon size={15} />
                  {node.name}
                  <CaretDownIcon size={12} />
                </Accordion.Trigger>
              </Accordion.Header>
              <Accordion.Content className={styles.treeChildren}>
                <FileTree
                  nodes={node.children}
                  selected={selected}
                  onSelect={onSelect}
                />
              </Accordion.Content>
            </Accordion.Item>
          </Accordion.Root>
        ) : (
          <button
            key={node.path}
            onClick={() => onSelect(node.path)}
            title={node.path}
            data-selected={selected === node.path}
            aria-current={selected === node.path ? "true" : undefined}
          >
            <FileTextIcon size={15} />
            <span>{node.name}</span>
          </button>
        ),
      )}
    </>
  );
}
function SkillViewer({ skill }: { skill: Skill }) {
  const [files, setFiles] = useState<SkillFile[]>([]),
    [path, setPath] = useState("SKILL.md"),
    [content, setContent] = useState<string | null>(null),
    [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    systemRequest<{ files: SkillFile[] }>(`skills/${skill.name}`, {
      signal: controller.signal,
    })
      .then((r) => setFiles(r.files))
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [skill.name]);
  useEffect(() => {
    const controller = new AbortController();
    setContent(null);
    setError(null);
    systemRequest<{ content: string }>(
      `skills/${skill.name}/file?path=${encodeURIComponent(path)}`,
      { signal: controller.signal },
    )
      .then((r) => setContent(r.content))
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [skill.name, path]);
  const active = files.find((f) => f.path === path);
  return (
    <div className={styles.fileLayout}>
      <nav className={styles.fileTree} aria-label="Skill files">
        <p>{files.length} files · Read only</p>
        <FileTree nodes={treeOf(files)} selected={path} onSelect={setPath} />
      </nav>
      <section className={styles.fileView}>
        <header className={styles.fileBar}>
          <code>{path}</code>
          <Tag>{active ? `${(active.size / 1024).toFixed(1)} KB` : "Text"}</Tag>
        </header>
        {error ? (
          <div style={{ padding: 20 }}>
            <ErrorMessage message={error} />
          </div>
        ) : content === null ? (
          <p className={styles.loading} role="status">
            Loading file…
          </p>
        ) : path.endsWith(".md") ? (
          <div className={styles.markdown}>
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                img: () => null,
                a: ({ href, children }) => {
                  if (href && !/^(https?:|mailto:|#)/.test(href)) {
                    const target = new URL(
                      href,
                      `https://skill.local/${path}`,
                    ).pathname.slice(1);
                    if (files.some((f) => f.path === target))
                      return (
                        <button
                          className={styles.textButton}
                          style={{ textDecoration: "underline" }}
                          onClick={() => setPath(target)}
                        >
                          {children}
                        </button>
                      );
                  }
                  return (
                    <a href={href} target="_blank" rel="noopener noreferrer">
                      {children}
                    </a>
                  );
                },
              }}
            >
              {content.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, "")}
            </ReactMarkdown>
          </div>
        ) : (
          <pre className={styles.fileCode}>{content}</pre>
        )}
      </section>
    </div>
  );
}
