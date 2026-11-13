"use client";
import { useState, type FormEvent } from "react";
import Link from "next/link";
import { toast } from "sonner";
import { PlugsConnectedIcon } from "@phosphor-icons/react/dist/csr/PlugsConnected";
import { PlusIcon } from "@phosphor-icons/react/dist/csr/Plus";
import { TrashIcon } from "@phosphor-icons/react/dist/csr/Trash";
import { ArrowClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowClockwise";
import { useSystem, useUsageStats } from "./system-context";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { AgentDetail, MCPServer, MCPTool } from "@/lib/system-types";
import {
  Button,
  Check,
  PageHeading,
  Refresh,
  Tag,
  Status,
  Empty,
  Field,
  Input,
  Textarea,
  Select,
  ToggleRow,
  Sheet,
  FormFooter,
  ErrorMessage,
  Confirm,
  EditorTabs,
  SchemaView,
  Notice,
} from "./system-ui";
import { Card } from "../ui/card";
import styles from "./system.module.css";
const blank: MCPServer = {
  key: "",
  name: "",
  transport: "stdio",
  command: "",
  args: [],
  url: "",
  env_refs: {},
  header_refs: {},
  enabled: true,
  timeout_seconds: 90,
  tools: [],
};
export function MCPPage() {
  const { data, loading, reload } = useSystem();
  const { stats, reload: reloadStats } = useUsageStats();
  const { mcp, agents } = data!;
  const [editing, setEditing] = useState<MCPServer | null>(null),
    [creating, setCreating] = useState(false),
    [busy, setBusy] = useState(false),
    [deleting, setDeleting] = useState<MCPServer | null>(null),
    [bindingBusy, setBindingBusy] = useState<string | null>(null),
    [query, setQuery] = useState("");
  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await systemRequest(`mcp/${deleting.key}`, { method: "DELETE" });
      toast.success("MCP server removed");
      setDeleting(null);
      await reload();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function toggleAgent(serverKey: string, agentKey: string, assign: boolean) {
    setBindingBusy(agentKey);
    try {
      const detail = await systemRequest<AgentDetail>(`agents/${agentKey}`);
      const current = detail.mcp.map((s) => s.key);
      const mcp = assign
        ? [...new Set([...current, serverKey])]
        : current.filter((k) => k !== serverKey);
      await putSystem(`agents/${agentKey}/bindings`, {
        tools: detail.tools,
        skills: detail.skills,
        mcp,
      });
      toast.success(
        `${serverKey} ${assign ? "granted to" : "revoked from"} ${agentKey}`,
      );
      await reload();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBindingBusy(null);
    }
  }
  const assignable = agents.filter(
    (a) => !["goals", "mainagent", "reporter"].includes(a.role),
  );
  const filtered = mcp.filter((s) =>
    `${s.name} ${s.key} ${s.command} ${s.url}`
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  return (
    <>
      <PageHeading
        title="MCP"
        description="Connect external tool servers and make them available to your agents."
      >
        <Refresh
          onClick={() => {
            void reload();
            void reloadStats();
          }}
          busy={loading}
        />
        <Button
          variant="primary"
          onClick={() => {
            setEditing({ ...blank });
            setCreating(true);
          }}
        >
          <PlusIcon size={15} />
          Add server
        </Button>
      </PageHeading>
      <div className={styles.toolbar}>
        <Input
          aria-label="Search MCP servers"
          placeholder="Search servers…"
          style={{ maxWidth: 300 }}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <span>{mcp.length} servers</span>
      </div>
      {filtered.length ? (
        <div className={styles.grid}>
          {filtered.map((server) => {
            const assigned = agents.filter((a) =>
              a.mcp_keys.includes(server.key),
            );
            const prefix = `mcp__${server.key}__`;
            const calls = (stats?.tools ?? [])
              .filter((u) => u.name.startsWith(prefix))
              .reduce((sum, u) => sum + u.calls, 0);
            return (
              <Card className={styles.card} key={server.key}>
                <button
                  className={styles.cardMain}
                  onClick={() => {
                    setEditing(server);
                    setCreating(false);
                  }}
                >
                  <div className={styles.cardTop}>
                    <PlugsConnectedIcon className={styles.cardIcon} size={21} />
                    <div className={styles.grow}>
                      <div className={styles.cardName}>{server.name}</div>
                      <div className={styles.cardKey}>{server.key}</div>
                    </div>
                    <Tag tone="blue">{server.transport.toUpperCase()}</Tag>
                  </div>
                  <p className={`${styles.cardDescription} ${styles.mono}`}>
                    {server.transport === "stdio"
                      ? [server.command, ...server.args].join(" ")
                      : server.url}
                  </p>
                  <div className={styles.cardMeta} style={{ marginTop: 14 }}>
                    <span>
                      <b>{server.tools.length || "—"}</b>{" "}
                      {server.tools.length
                        ? "tools discovered"
                        : "Not discovered"}
                    </span>
                    <span>·</span>
                    <span>
                      <b>{calls}</b> calls
                    </span>
                    <span>·</span>
                    <span>{server.timeout_seconds}s timeout</span>
                  </div>
                </button>
                <div className={styles.visibility}>
                  <p className={styles.visibilityLabel}>
                    Visibility (per-agent)
                  </p>
                  <div className={styles.visibilityList}>
                    {assignable.map((a) => (
                      <span key={a.key} className={styles.visibilityItem}>
                        <Check
                          checked={assigned.some((x) => x.key === a.key)}
                          onCheckedChange={(v) =>
                            void toggleAgent(server.key, a.key, v)
                          }
                          disabled={
                            bindingBusy === a.key ||
                            (!server.enabled &&
                              !assigned.some((x) => x.key === a.key))
                          }
                          label={a.name}
                        />
                      </span>
                    ))}
                  </div>
                </div>
                <footer className={styles.cardFooter}>
                  <Status enabled={server.enabled} />
                  <button
                    className={styles.iconButton}
                    data-danger
                    aria-label={`Delete ${server.name}`}
                    onClick={() => setDeleting(server)}
                  >
                    <TrashIcon size={16} />
                  </button>
                </footer>
              </Card>
            );
          })}
        </div>
      ) : (
        <Empty
          title={query ? "No matching servers" : "No MCP servers configured"}
        >
          Add a server to extend the tools available to agents.
        </Empty>
      )}
      <Sheet
        open={!!editing}
        onClose={() => setEditing(null)}
        title={creating ? "Add MCP server" : (editing?.name ?? "MCP server")}
        description="Configure the connection and inspect the tools exposed by this server."
        pending={busy}
      >
        {editing && (
          <ServerEditor
            key={creating ? "new" : editing.key}
            value={editing}
            creating={creating}
            busy={busy}
            setBusy={setBusy}
            onClose={() => setEditing(null)}
            existingKeys={mcp.map((s) => s.key)}
          />
        )}
      </Sheet>
      <Confirm
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title={`Remove ${deleting?.name ?? "server"}?`}
        description="The server will be unassigned from every agent. Installed browser software and existing task history are preserved."
        pending={busy}
        onConfirm={() => void remove()}
        action="Remove server"
      />
    </>
  );
}
function pairs(text: string) {
  const out: Record<string, string> = {};
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const i = line.indexOf("=");
    if (i < 1 || !/^[A-Z_][A-Z0-9_]*$/.test(line.slice(i + 1).trim()))
      throw new Error(
        "Use NAME=BACKEND_ENV_VAR on each credential-reference line.",
      );
    out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}
const pairText = (value: Record<string, string>) =>
  Object.entries(value)
    .map(([k, v]) => `${k}=${v}`)
    .join("\n");
function ServerEditor({
  value,
  creating,
  busy,
  setBusy,
  onClose,
  existingKeys,
}: {
  value: MCPServer;
  creating: boolean;
  busy: boolean;
  setBusy: (v: boolean) => void;
  onClose: () => void;
  existingKeys: string[];
}) {
  const { reload, data } = useSystem();
  const { stats } = useUsageStats();
  const [form, setForm] = useState(value),
    [tab, setTab] = useState("config"),
    [error, setError] = useState<string | null>(null),
    [args, setArgs] = useState(value.args.join("\n")),
    [env, setEnv] = useState(pairText(value.env_refs)),
    [headers, setHeaders] = useState(pairText(value.header_refs)),
    [tools, setTools] = useState(value.tools),
    [selected, setSelected] = useState<string | null>(null);
  const set = <K extends keyof MCPServer>(key: K, value: MCPServer[K]) =>
    setForm((f) => ({ ...f, [key]: value }));
  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (creating && existingKeys.includes(form.key))
        throw new Error("This server key already exists. Choose another key.");
      const { tools: ignored, ...body } = form;
      await putSystem("mcp", {
        ...body,
        args: args
          .split("\n")
          .map((v) => v.trim())
          .filter(Boolean),
        env_refs: pairs(env),
        header_refs: pairs(headers),
      });
      toast.success(creating ? "MCP server added" : "MCP server saved");
      await reload();
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function discover() {
    setError(null);
    setBusy(true);
    try {
      const next = await systemRequest<MCPTool[]>(`mcp/${form.key}/discover`, {
        method: "POST",
      });
      setTools(next);
      setSelected(null);
      toast.success(`${next.length} tools discovered`);
      await reload();
    } catch (e) {
      setError((e as Error).message);
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const assigned = data!.agents.filter((a) => a.mcp_keys.includes(value.key));
  return (
    <EditorTabs
      value={tab}
      onChange={setTab}
      tabs={[
        {
          key: "config",
          label: "Configuration",
          content: (
            <form className={styles.editor} onSubmit={(e) => void submit(e)}>
              <div className={styles.editorBody}>
                <ErrorMessage message={error} />
                <div className={styles.formGrid}>
                  <Field label="Server name">
                    <Input
                      required
                      value={form.name}
                      maxLength={120}
                      onChange={(e) => set("name", e.target.value)}
                      placeholder="Browser"
                    />
                  </Field>
                  <Field
                    label="Server key"
                    hint="A stable name used in agent tool names."
                  >
                    <Input
                      required
                      pattern={"[a-z][a-z0-9_\\-]{0,63}"}
                      maxLength={64}
                      value={form.key}
                      disabled={!creating}
                      onChange={(e) => set("key", e.target.value)}
                      placeholder="browser"
                    />
                  </Field>
                </div>
                <hr className={styles.formDivider} />
                <Field label="Transport">
                  <Select
                    label="MCP transport"
                    value={form.transport}
                    onValueChange={(v) =>
                      set("transport", v as MCPServer["transport"])
                    }
                    options={[
                      { value: "stdio", label: "Standard I/O (stdio)" },
                      { value: "http", label: "Streamable HTTP" },
                      { value: "sse", label: "Server-sent events" },
                    ]}
                  />
                </Field>
                {form.transport === "stdio" ? (
                  <>
                    <Field
                      label="Command"
                      hint="Executable available inside the backend container. Arguments belong in the next field."
                    >
                      <Input
                        required
                        value={form.command}
                        maxLength={1000}
                        onChange={(e) => set("command", e.target.value)}
                        placeholder="playwright-mcp"
                        spellCheck={false}
                      />
                    </Field>
                    <Field
                      label="Arguments"
                      hint="One argument per line. No shell quoting is needed."
                    >
                      <Textarea
                        rows={4}
                        className={styles.codeEditor}
                        value={args}
                        onChange={(e) => setArgs(e.target.value)}
                        placeholder={"--headless\n--no-sandbox"}
                        spellCheck={false}
                      />
                    </Field>
                    <Field
                      label="Environment references"
                      hint="Map each subprocess variable to a backend environment variable: TOKEN=MCP_TOKEN."
                    >
                      <Textarea
                        rows={3}
                        value={env}
                        onChange={(e) => setEnv(e.target.value)}
                        className={styles.codeEditor}
                        placeholder="TOKEN=MCP_TOKEN"
                        spellCheck={false}
                      />
                    </Field>
                  </>
                ) : (
                  <>
                    <Field label="Server URL">
                      <Input
                        type="url"
                        required
                        value={form.url}
                        onChange={(e) => set("url", e.target.value)}
                        placeholder="http://mcp-server:8000/mcp"
                      />
                    </Field>
                    <Field
                      label="Header references"
                      hint="Map a header to a backend environment variable: Authorization=MCP_AUTH_HEADER."
                    >
                      <Textarea
                        rows={3}
                        value={headers}
                        onChange={(e) => setHeaders(e.target.value)}
                        className={styles.codeEditor}
                        placeholder="Authorization=MCP_AUTH_HEADER"
                        spellCheck={false}
                      />
                    </Field>
                  </>
                )}
                <Field label="Request timeout (seconds)">
                  <Input
                    type="number"
                    min={1}
                    max={300}
                    required
                    value={form.timeout_seconds}
                    onChange={(e) =>
                      set("timeout_seconds", Number(e.target.value))
                    }
                  />
                </Field>
                <ToggleRow
                  checked={form.enabled}
                  onChange={(v) => set("enabled", v)}
                  label="Enable server"
                  description="Only enabled servers can be assigned and connected."
                />
                {!creating && (
                  <>
                    <hr className={styles.formDivider} />
                    <h3 className={styles.formSection}>Assigned agents</h3>
                    <p className={styles.muted}>
                      {assigned.map((a) => a.name).join(", ") ||
                        "Not assigned to an agent yet."}
                    </p>
                    <Link href="/system/agents" className={styles.textButton}>
                      Manage agent assignments ↗
                    </Link>
                  </>
                )}
              </div>
              <FormFooter
                pending={busy}
                onCancel={onClose}
                label={creating ? "Add server" : "Save server"}
              />
            </form>
          ),
        },
        ...(!creating
          ? [
              {
                key: "tools",
                label: (
                  <>
                    Tools <Tag>{tools.length}</Tag>
                  </>
                ),
                content: (
                  <div className={styles.editorBody}>
                    <div className={styles.bindingToolbar}>
                      <span className={styles.muted}>
                        Tools from the saved server configuration.
                      </span>
                      <Button
                        onClick={() => void discover()}
                        disabled={busy || !value.enabled}
                      >
                        <ArrowClockwiseIcon size={14} />
                        {busy ? "Discovering…" : "Discover tools"}
                      </Button>
                    </div>
                    <ErrorMessage message={error} />
                    {!value.enabled && (
                      <Notice>
                        Enable and save the server before discovering tools.
                      </Notice>
                    )}
                    {tools.length ? (
                      <>
                        <div className={styles.bindingList}>
                          {tools.map((t) => (
                            <div className={styles.bindingRow} key={t.name}>
                              <div>
                                <button
                                  className={styles.textButton}
                                  onClick={() =>
                                    setSelected(
                                      selected === t.name ? null : t.name,
                                    )
                                  }
                                >
                                  <code>{t.name}</code>
                                </button>
                                <span className={styles.rankCount}>
                                  {" "}
                                  ·{" "}
                                  {stats?.tools.find(
                                    (u) =>
                                      u.name === `mcp__${value.key}__${t.name}`,
                                  )?.calls ?? 0}{" "}
                                  calls
                                </span>
                                <p>{t.description}</p>
                                {selected === t.name && (
                                  <div style={{ marginTop: 16 }}>
                                    <SchemaView schema={t.inputSchema} />
                                  </div>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      </>
                    ) : (
                      <Empty title="No tool catalog yet">
                        Discover tools to check the saved connection and load
                        its tool schemas.
                      </Empty>
                    )}
                  </div>
                ),
              },
            ]
          : []),
      ]}
    />
  );
}
