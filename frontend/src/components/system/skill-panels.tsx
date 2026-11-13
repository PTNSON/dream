"use client";

import { useEffect, useState, type FormEvent } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { systemRequest } from "@/lib/system-client";
import type {
  AgentSummary, MCPServer, Skill, SkillCall, SkillDetail, SkillUsage, UsageStats,
} from "@/lib/system-types";
import {
  Button, Check, EditorTabs, ErrorMessage, Field, FormFooter, Input, Tag, Textarea,
} from "./system-ui";
import system from "./system.module.css";
import styles from "./skills.module.css";

export const formatCallDate = (date: string | null | undefined) =>
  date ? new Date(date).toLocaleString([], {
    month: "2-digit", day: "2-digit", hour: "numeric", minute: "2-digit",
  }) : "—";

export function SkillOverview({
  skills, stats, onOpen,
}: {
  skills: Skill[];
  stats: UsageStats | null;
  onOpen: (name: string) => void;
}) {
  const installed = new Set(skills.map(({ name }) => name));
  const usage = stats?.skills.filter((item) => installed.has(item.skill_name)) ?? [];
  const missingCalls = stats?.skills.filter((item) => !installed.has(item.skill_name))
    .reduce((sum, item) => sum + item.calls, 0) ?? 0;
  const usedNames = new Set(usage.map((item) => item.skill_name));
  const unused = skills.filter(({ name }) => !usedNames.has(name));
  const ranking = [...usage].sort((a, b) => b.calls - a.calls).slice(0, 8);
  const recent = [...usage].sort((a, b) =>
    (b.last_call ?? "").localeCompare(a.last_call ?? ""),
  ).slice(0, 6);
  const metrics = [
    { title: "Total skills", value: skills.length, note: stats && `${usage.length} called` },
    { title: "Total calls", value: stats && usage.reduce((sum, item) => sum + item.calls, 0) },
    { title: "Unused", value: stats && unused.length, note: stats && (unused.length ? "Never loaded by an agent" : "All skills used") },
    { title: "Unmatched calls", value: stats && missingCalls, note: stats && "Calls to skills no longer installed" },
  ];

  return (
    <div className={styles.overview}>
      <header className={styles.panelHeading}>
        <h2>Skill library overview</h2>
        <p>{skills.length
          ? "Select a skill to manage its files, visibility and call history."
          : "Create a skill or upload a ZIP archive to start your library."}</p>
      </header>
      <div className={styles.metrics}>
        {metrics.map(({ title, value, note }) => (
          <div key={title} className={styles.metric}>
            <strong>{value ?? "—"}</strong>
            <span>{title}</span>
            {note && <small>{note}</small>}
          </div>
        ))}
      </div>
      <section>
        <h3 className={styles.label}>Call ranking</h3>
        {ranking.length ? ranking.map((item) => (
          <button type="button" key={item.skill_name} className={styles.rankRow}
            onClick={() => onOpen(item.skill_name)}>
            <code title={item.skill_name}>{item.skill_name}</code>
            <span className={styles.rankTrack} aria-hidden="true">
              <span style={{ width: `${100 * item.calls / ranking[0].calls}%` }} />
            </span>
            <span>{item.calls} {item.calls === 1 ? "call" : "calls"}</span>
          </button>
        )) : <p className={styles.emptyRanking}>{stats ? "No skill call records yet." : "Usage data unavailable."}</p>}
      </section>
      <div className={styles.overviewColumns}>
        <section>
          <h3 className={styles.label}>Recent calls</h3>
          {recent.length ? recent.map((item) => (
            <button type="button" className={styles.recentRow} key={item.skill_name}
              onClick={() => onOpen(item.skill_name)}>
              <code title={item.skill_name}>{item.skill_name}</code>
              <time dateTime={item.last_call ?? undefined}>{formatCallDate(item.last_call)}</time>
            </button>
          )) : <p className={styles.muted}>{stats ? "No records yet." : "—"}</p>}
        </section>
        <section>
          <h3 className={styles.label}>Unused skills {stats && unused.length > 0 && <span>({unused.length})</span>}</h3>
          <div className={styles.tags}>
            {stats && unused.map(({ name }) => (
              <button type="button" className={styles.skillTag} key={name}
                onClick={() => onOpen(name)} title={name}>{name}</button>
            ))}
            {(!stats || !unused.length) && <p className={styles.muted}>
              {stats && skills.length ? "All skills have been called." : "—"}
            </p>}
          </div>
        </section>
      </div>
    </div>
  );
}

export function SkillDetails({
  skill, detail, agents, servers, usage, refreshKey, busy, onVisibility, onMcp, onOpenFile,
}: {
  skill: Skill;
  detail?: SkillDetail;
  agents: AgentSummary[];
  servers: MCPServer[];
  usage: SkillUsage | undefined;
  refreshKey: number;
  busy: boolean;
  onVisibility: (key: string, visible: boolean) => void;
  onMcp: (names: string[]) => void;
  onOpenFile: () => void;
}) {
  const [calls, setCalls] = useState<SkillCall[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setCalls(null);
    setError(null);
    systemRequest<{ calls: SkillCall[] }>(`skills/${skill.name}/usage`, { signal: controller.signal })
      .then((result) => setCalls(result.calls))
      .catch((e) => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [skill.name, refreshKey]);
  const references = detail?.mcps ?? [];
  const options = [...new Set([...servers.map((server) => server.name), ...references])];
  const last = formatCallDate(usage?.last_call);

  return (
    <div className={styles.detail}>
      <header className={styles.detailHeader}>
        <div className={styles.panelHeading}>
          <h2><code>{skill.name}</code></h2>
          {skill.description && <p>{skill.description}</p>}
          {(detail?.license || detail?.compatibility) && <div className={styles.tags}>
            {detail.license && <Tag>License: {detail.license}</Tag>}
            {detail.compatibility && <Tag>{detail.compatibility}</Tag>}
          </div>}
        </div>
        <Button className={styles.smallButton} disabled={busy} onClick={onOpenFile}>Open SKILL.md</Button>
      </header>
      <div className={styles.detailColumns}>
        <div className={styles.settings}>
          <section>
            <h3 className={styles.label}>MCP references</h3>
            <p className={styles.muted}>Stored in SKILL.md. Manage MCP access in System / Agent.</p>
            <div className={styles.choices}>
              {options.map((name) => (
                <Check key={name} label={name} checked={references.includes(name)}
                  disabled={!detail || busy} onCheckedChange={(checked) =>
                    onMcp(checked ? [...references, name] : references.filter((item) => item !== name))
                  } />
              ))}
              {!options.length && <p className={styles.muted}>No MCP servers configured.</p>}
            </div>
          </section>
          <section>
            <h3 className={styles.label}>Agent visibility</h3>
            <div className={styles.choices}>
              {agents.map((agent) => (
                <Check key={agent.key} label={agent.name} checked={agent.skills.includes(skill.name)}
                  disabled={busy} onCheckedChange={(checked) => onVisibility(agent.key, checked)} />
              ))}
              {!agents.length && <p className={styles.muted}>No agents can be assigned this skill.</p>}
            </div>
          </section>
        </div>
        <section className={styles.callStats}>
          <h3 className={styles.label}>Call statistics</h3>
          <div className={styles.detailMetrics}>
            <div className={styles.metric}><strong>{usage?.calls ?? 0}</strong><span>Total calls</span></div>
            <div className={styles.metric}><strong>{usage?.tasks ?? 0}</strong><span>Tasks reached</span></div>
            <div className={styles.metric}><strong title={last}>{last}</strong><span>Last called</span></div>
          </div>
          {!!usage?.callers.length && <div className={styles.tags}>
            <span className={styles.muted}>Callers</span>
            {usage.callers.map((name) => <Tag key={name}>{name}</Tag>)}
          </div>}
          <ErrorMessage message={error} />
          {!error && (calls === null ? <p className={styles.muted} role="status">Loading calls…</p>
            : calls.length === 0 ? <p className={styles.muted}>No call records yet.</p>
            : <div className={styles.calls}>
              <p className={styles.callsHeading}>Recent calls ({calls.length})</p>
              <div className={styles.callList}>
                {calls.map((call, index) => (
                  <div className={styles.callRow} key={index}>
                    <time dateTime={call.created_at}>{formatCallDate(call.created_at)}</time>
                    <Tag>{call.agent_key}</Tag>
                    <span>{call.exploration_id ? `Task ${call.exploration_id}` : "—"}</span>
                  </div>
                ))}
              </div>
            </div>)}
        </section>
      </div>
    </div>
  );
}

export function SkillMarkdown({
  content, path, files, onOpen,
}: {
  content: string;
  path: string;
  files: string[];
  onOpen: (path: string) => void;
}) {
  return (
    <div className={system.markdown}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
        img: () => null,
        a: ({ href, children }) => {
          if (!href || href.startsWith("#")) return <a href={href}>{children}</a>;
          try {
            const base = `https://skill.local/${path.split("/").map(encodeURIComponent).join("/")}`;
            const url = new URL(href, base);
            const target = decodeURIComponent(url.pathname.slice(1));
            if (url.origin === "https://skill.local" && files.includes(target))
              return <button className={system.textButton} type="button"
                onClick={() => onOpen(target)}>{children}</button>;
            if (url.origin === "https://skill.local") return <span>{children}</span>;
          } catch {
            return <span>{children}</span>;
          }
          return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
        },
      }}>
        {path === "SKILL.md"
          ? content.replace(/^\uFEFF?\s*---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/, "")
          : content}
      </ReactMarkdown>
    </div>
  );
}

export type NewSkill = {
  name: string;
  description: string;
  license: string;
  compatibility: string;
  instructions: string;
  mcps: string[];
};

export function NewSkillForm({
  agents, servers, pending, onCancel, onCreate,
}: {
  agents: AgentSummary[];
  servers: MCPServer[];
  pending: boolean;
  onCancel: () => void;
  onCreate: (form: NewSkill, visibility: string[]) => Promise<void>;
}) {
  const [form, setForm] = useState<NewSkill>({
    name: "", description: "", license: "", compatibility: "", instructions: "", mcps: [],
  });
  const [visibility, setVisibility] = useState<string[]>([]);
  const [tab, setTab] = useState("basic");
  const [error, setError] = useState<string | null>(null);
  const change = (key: keyof Omit<NewSkill, "mcps">, value: string) =>
    setForm((previous) => ({ ...previous, [key]: value }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    const name = form.name.trim();
    const description = form.description.trim();
    if (!/^[a-z][a-z0-9_-]{0,63}$/.test(name) || !description) {
      setTab("basic");
      setError(!description && name
        ? "Enter a description."
        : "Enter a name starting with a lowercase letter, using up to 64 letters, digits, hyphens or underscores.");
      return;
    }
    setError(null);
    try {
      await onCreate({ ...form, name, description }, visibility);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <form className={system.editor} onSubmit={(event) => void submit(event)}>
      {error && <div className={styles.formError}><ErrorMessage message={error} /></div>}
      <EditorTabs value={tab} onChange={setTab} tabs={[
        { key: "basic", label: "Basic information", content: (
          <div className={system.editorBody}>
            <Field label="Name" hint="Lowercase letters, digits, hyphens or underscores.">
              <Input value={form.name} maxLength={64} placeholder="my-skill" aria-required
                disabled={pending} onChange={(event) => change("name", event.target.value)} />
            </Field>
            <Field label="Description">
              <Textarea value={form.description} rows={2} maxLength={500} aria-required
                disabled={pending} onChange={(event) => change("description", event.target.value)} />
            </Field>
            <div className={system.formGrid}>
              <Field label="License">
                <Input value={form.license} maxLength={200} placeholder="MIT"
                  disabled={pending} onChange={(event) => change("license", event.target.value)} />
              </Field>
              <Field label="Compatibility">
                <Input value={form.compatibility} maxLength={500} placeholder="Requires Python 3"
                  disabled={pending} onChange={(event) => change("compatibility", event.target.value)} />
              </Field>
            </div>
            <Field label="Body" hint="Leave blank to create a starter SKILL.md.">
              <Textarea value={form.instructions} rows={10} maxLength={100000}
                disabled={pending} onChange={(event) => change("instructions", event.target.value)} />
            </Field>
          </div>
        ) },
        { key: "mcp", label: "MCP references", content: (
          <div className={system.editorBody}>
            <p className={styles.muted}>Selected servers are referenced in SKILL.md.</p>
            {servers.map((server) => <Check key={server.key} label={server.name}
              checked={form.mcps.includes(server.name)} disabled={pending}
              onCheckedChange={(checked) => setForm((previous) => ({
                ...previous,
                mcps: checked ? [...previous.mcps, server.name] : previous.mcps.filter((name) => name !== server.name),
              }))} />)}
            {!servers.length && <p className={styles.muted}>No MCP servers configured.</p>}
          </div>
        ) },
        { key: "visibility", label: "Visibility", content: (
          <div className={system.editorBody}>
            {agents.map((agent) => <Check key={agent.key} label={agent.name}
              checked={visibility.includes(agent.key)} disabled={pending}
              onCheckedChange={(checked) => setVisibility((previous) =>
                checked ? [...previous, agent.key] : previous.filter((key) => key !== agent.key),
              )} />)}
            {!agents.length && <p className={styles.muted}>No agents can be assigned this skill.</p>}
          </div>
        ) },
      ]} />
      <FormFooter pending={pending} label="Create skill" onCancel={onCancel} />
    </form>
  );
}
