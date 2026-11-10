"use client";
import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { TrashIcon } from "@phosphor-icons/react/dist/csr/Trash";
import { ArrowCounterClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowCounterClockwise";
import { useSystem } from "./system-context";
import { systemRequest, putSystem } from "@/lib/system-client";
import type {
  AgentDetail,
  AgentBindings,
  AgentConfig,
} from "@/lib/system-types";
import {
  Sheet,
  EditorTabs,
  ErrorMessage,
  Field,
  Input,
  Textarea,
  FormFooter,
  Select,
  ToggleRow,
  Button,
  Tag,
  Check,
  Notice,
  Empty,
  Confirm,
  Disclosure,
} from "./system-ui";
import { agentLabel, configBody } from "./agent-utils";
import { AgentTriggers } from "./agent-triggers";
import styles from "./system.module.css";
export function AgentEditor({
  agentKey,
  onClose,
}: {
  agentKey: string | null;
  onClose: () => void;
}) {
  const [agent, setAgent] = useState<AgentDetail | null>(null),
    [error, setError] = useState<string | null>(null),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    setAgent(null);
    setError(null);
    if (!agentKey) return;
    const controller = new AbortController();
    systemRequest<AgentDetail>(`agents/${agentKey}`, {
      signal: controller.signal,
    })
      .then(setAgent)
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [agentKey]);
  return (
    <Sheet
      open={!!agentKey}
      onClose={onClose}
      title={agent ? agentLabel(agent) : "Agent configuration"}
      description={
        agent
          ? `${agent.key} · ${agent.builtin ? "Built-in workflow agent" : "Custom specialist"}`
          : "Loading agent settings…"
      }
      pending={busy}
    >
      {error ? (
        <div className={styles.editorBody}>
          <ErrorMessage message={error} />
        </div>
      ) : agent ? (
        <Editor
          key={agent.key}
          value={agent}
          busy={busy}
          setBusy={setBusy}
          onClose={onClose}
        />
      ) : (
        <p className={styles.loading} role="status">
          Loading agent…
        </p>
      )}
    </Sheet>
  );
}
function Editor({
  value,
  busy,
  setBusy,
  onClose,
}: {
  value: AgentDetail;
  busy: boolean;
  setBusy: (v: boolean) => void;
  onClose: () => void;
}) {
  const { data, reload } = useSystem();
  const [agent, setAgent] = useState(value),
    [tab, setTab] = useState("prompt"),
    [deleting, setDeleting] = useState(false);
  const summary = data!.agents.find((a) => a.key === agent.key);
  const [bindings, setBindings] = useState<AgentBindings>({
    tools: summary?.tools ?? agent.tools,
    skills: agent.skills,
    mcp: summary?.mcp_keys ?? agent.mcp.map((s) => s.key),
  });
  const canProbe = !["goals", "mainagent", "reporter"].includes(agent.role);
  async function update(next: AgentDetail) {
    setAgent(next);
    await reload();
  }
  async function remove() {
    setBusy(true);
    try {
      await systemRequest(`agents/${agent.key}`, { method: "DELETE" });
      toast.success("Custom agent deleted");
      setDeleting(false);
      onClose();
      await reload();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function bindingTab(kind: keyof AgentBindings) {
    return (
      <BindingEditor
        agent={agent}
        kind={kind}
        bindings={bindings}
        onChange={setBindings}
        busy={busy}
        setBusy={setBusy}
        onSaved={update}
      />
    );
  }
  return (
    <>
      <EditorTabs
        value={tab}
        onChange={setTab}
        tabs={[
          {
            key: "prompt",
            label: "Prompt",
            content: (
              <PromptEditor
                agent={agent}
                onSaved={update}
                busy={busy}
                setBusy={setBusy}
              />
            ),
          },
          {
            key: "settings",
            label: "Settings",
            content: (
              <SettingsEditor
                agent={agent}
                onSaved={update}
                busy={busy}
                setBusy={setBusy}
                onDelete={() => setDeleting(true)}
              />
            ),
          },
          ...(canProbe
            ? [
                {
                  key: "mcp",
                  label: (
                    <>
                      MCP <Tag>{bindings.mcp.length}</Tag>
                    </>
                  ),
                  content: bindingTab("mcp"),
                },
                {
                  key: "skills",
                  label: (
                    <>
                      Skills <Tag>{bindings.skills.length}</Tag>
                    </>
                  ),
                  content: bindingTab("skills"),
                },
              ]
            : []),
          {
            key: "tools",
            label: (
              <>
                Tools <Tag>{bindings.tools.length}</Tag>
              </>
            ),
            content: bindingTab("tools"),
          },
          ...(["reporter", "custom"].includes(agent.role)
            ? [
                {
                  key: "triggers",
                  label: "Triggers",
                  content: (
                    <AgentTriggers
                      agentKey={agent.key}
                      role={agent.role}
                      busy={busy}
                      setBusy={setBusy}
                    />
                  ),
                },
              ]
            : []),
        ]}
      />
      <Confirm
        open={deleting}
        onClose={() => setDeleting(false)}
        title={`Delete ${agent.name}?`}
        description="This removes the custom agent, its prompt revisions and resource assignments. An agent with saved conversations cannot be deleted."
        pending={busy}
        onConfirm={() => void remove()}
      />
    </>
  );
}
type EditorProps = {
  agent: AgentDetail;
  busy: boolean;
  setBusy: (v: boolean) => void;
  onSaved: (a: AgentDetail) => Promise<void>;
};
function SettingsEditor({
  agent,
  busy,
  setBusy,
  onSaved,
  onDelete,
}: EditorProps & { onDelete: () => void }) {
  const { data } = useSystem();
  const [form, setForm] = useState<AgentConfig>(configBody(agent)),
    [error, setError] = useState<string | null>(null);
  const set = <K extends keyof AgentConfig>(key: K, value: AgentConfig[K]) =>
    setForm((f) => ({ ...f, [key]: value }));
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const a = await putSystem<AgentDetail>(
        `agents/${agent.key}/config`,
        form,
      );
      await onSaved(a);
      toast.success("Agent settings saved");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const choices = data!.profiles
    .filter((p) => p.enabled || p.key === form.profile_key)
    .map((p) => ({
      value: p.key,
      label: `${p.name}${p.enabled ? "" : " (disabled)"}`,
    }));
  return (
    <form className={styles.editor} onSubmit={(e) => void save(e)}>
      <div className={styles.editorBody}>
        <ErrorMessage message={error} />
        <Field label="Name">
          <Input
            required
            value={form.name}
            maxLength={120}
            onChange={(e) => set("name", e.target.value)}
          />
        </Field>
        <Field label="Description">
          <Textarea
            value={form.description}
            maxLength={4000}
            onChange={(e) => set("description", e.target.value)}
            placeholder="Describe this agent's responsibility."
          />
        </Field>
        <Field
          label="Model profile"
          hint={`Environment default: ${data!.runtime.model}`}
        >
          <Select
            label="Agent model profile"
            value={form.profile_key || "__default"}
            onValueChange={(v) =>
              set("profile_key", v === "__default" ? null : v)
            }
            options={[
              { value: "__default", label: "Environment default" },
              ...choices,
            ]}
          />
        </Field>
        <hr className={styles.formDivider} />
        <h3 className={styles.formSection}>Execution limits</h3>
        <div className={styles.formGrid}>
          <Field label="Maximum model turns" hint="0 means unlimited.">
            <Input
              type="number"
              min={0}
              max={1000}
              required
              value={form.max_turns}
              onChange={(e) => set("max_turns", Number(e.target.value))}
            />
          </Field>
          <Field
            label="Run timeout (seconds)"
            hint="0 means unlimited. The task deadline still applies."
          >
            <Input
              type="number"
              min={0}
              max={86400}
              required
              value={form.run_seconds}
              onChange={(e) => set("run_seconds", Number(e.target.value))}
            />
          </Field>
        </div>
        {["custom", "reporter"].includes(agent.role) && (
          <div style={{ marginTop: 20 }}>
            <Field
              label="Parallel trigger jobs"
              hint="Task worker concurrency is configured separately on each Task."
            >
              <Input
                type="number"
                min={1}
                max={20}
                required
                value={form.max_parallel}
                onChange={(e) => set("max_parallel", Number(e.target.value))}
              />
            </Field>
          </div>
        )}
        <hr className={styles.formDivider} />
        <ToggleRow
          checked={form.enabled}
          onChange={(v) => set("enabled", v)}
          label="Enable agent"
          description="Allow this agent to run when its workflow is invoked."
        />
      </div>
      <FormFooter pending={busy} label="Save settings">
        {!agent.builtin && (
          <Button variant="danger" disabled={busy} onClick={onDelete}>
            <TrashIcon size={14} />
            Delete agent
          </Button>
        )}
      </FormFooter>
    </form>
  );
}
function PromptEditor({ agent, busy, setBusy, onSaved }: EditorProps) {
  const [body, setBody] = useState(agent.prompt),
    [error, setError] = useState<string | null>(null),
    [history, setHistory] = useState<
      { revision: number; body: string; created_at: string }[]
    >([]),
    [reset, setReset] = useState(false);
  useEffect(() => {
    const c = new AbortController();
    systemRequest<typeof history>(`agents/${agent.key}/prompts`, {
      signal: c.signal,
    })
      .then(setHistory)
      .catch(() => {});
    return () => c.abort();
  }, [agent.key, agent.prompt_revision]);
  async function save(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const a = await putSystem<AgentDetail>(`agents/${agent.key}/prompt`, {
        body,
        expected_revision: agent.prompt_revision,
      });
      await onSaved(a);
      toast.success(`Prompt saved as revision ${a.prompt_revision}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function restore() {
    setBusy(true);
    try {
      const a = await systemRequest<AgentDetail>(
        `agents/${agent.key}/prompt/reset`,
        { method: "POST" },
      );
      setBody(a.prompt);
      await onSaved(a);
      setReset(false);
      toast.success("Default prompt restored as a new revision");
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <form className={styles.editor} onSubmit={(e) => void save(e)}>
        <div className={styles.editorBody}>
          <div className={styles.bindingToolbar}>
            <Tag>Revision {agent.prompt_revision}</Tag>
            <Button disabled={busy} onClick={() => setReset(true)}>
              <ArrowCounterClockwiseIcon size={14} />
              Reset to default
            </Button>
          </div>
          <ErrorMessage message={error} />
          <Field
            label="System prompt"
            hint="Changes create a new revision and apply to the next agent invocation."
          >
            <Textarea
              className={`${styles.codeEditor} ${styles.promptEditor}`}
              value={body}
              onChange={(e) => setBody(e.target.value)}
              required
              maxLength={100000}
              spellCheck={false}
            />
          </Field>
          <Disclosure title={`Revision history (${history.length})`}>
            {history.map((h) => (
              <div
                key={h.revision}
                className={styles.historyRow}
                style={{ padding: "12px 14px" }}
              >
                <div>
                  <strong>Revision {h.revision}</strong>
                  <br />
                  <span>{new Date(h.created_at).toLocaleString()}</span>
                </div>
                <Button
                  disabled={busy}
                  onClick={() => {
                    setBody(h.body);
                    toast.message(
                      `Revision ${h.revision} loaded into the editor. Save to publish it.`,
                    );
                  }}
                >
                  Load into editor
                </Button>
              </div>
            ))}
          </Disclosure>
        </div>
        <FormFooter pending={busy} label="Save prompt">
          {body !== agent.prompt ? (
            <span className={styles.dirty}>Unsaved prompt changes</span>
          ) : (
            <small>Revision {agent.prompt_revision}</small>
          )}
        </FormFooter>
      </form>
      <Confirm
        open={reset}
        onClose={() => setReset(false)}
        title="Restore the default prompt?"
        description="A new revision will use the prompt shipped with Dream. Previous saved revisions remain available. Unsaved edits in this editor will be replaced."
        pending={busy}
        onConfirm={() => void restore()}
        action="Restore default"
      />
    </>
  );
}
function BindingEditor({
  agent,
  kind,
  bindings,
  onChange,
  busy,
  setBusy,
  onSaved,
}: EditorProps & {
  kind: keyof AgentBindings;
  bindings: AgentBindings;
  onChange: (v: AgentBindings) => void;
}) {
  const { data } = useSystem();
  const [query, setQuery] = useState(""),
    [error, setError] = useState<string | null>(null);
  const items =
    kind === "tools"
      ? data!.tools
          .filter((t) => t.roles.includes(agent.role))
          .map((t) => ({
            key: t.name,
            name: t.name,
            description: t.description,
            enabled: t.enabled,
          }))
      : kind === "skills"
        ? data!.skills.map((s) => ({
            key: s.name,
            name: s.name,
            description: s.description,
            enabled: true,
          }))
        : data!.mcp.map((s) => {
            const workerOnly =
              s.key === "browser" &&
              s.transport === "stdio" &&
              s.command === "playwright-mcp" &&
              agent.role !== "worker";
            return {
              key: s.key,
              name: s.name,
              description: workerOnly
                ? "The managed browser requires a Worker intent and its recording proxy."
                : s.transport === "stdio"
                  ? [s.command, ...s.args].join(" ")
                  : s.url,
              enabled: s.enabled && !workerOnly,
            };
          });
  const visible = items.filter((i) =>
    `${i.name} ${i.description}`.toLowerCase().includes(query.toLowerCase()),
  );
  function toggle(key: string, checked: boolean) {
    onChange({
      ...bindings,
      [kind]: checked
        ? [...new Set([...bindings[kind], key])]
        : bindings[kind].filter((k) => k !== key),
    });
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const next = await putSystem<AgentDetail>(
        `agents/${agent.key}/bindings`,
        bindings,
      );
      onChange({
        tools: next.tools,
        skills: next.skills,
        mcp: next.mcp.map((s) => s.key),
      });
      await onSaved(next);
      toast.success("Agent assignments saved");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className={styles.editor} onSubmit={(e) => void save(e)}>
      <div className={styles.editorBody}>
        <ErrorMessage message={error} />
        <div className={styles.bindingToolbar}>
          <Input
            aria-label={`Search agent ${kind}`}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={`Search ${kind}…`}
            style={{ maxWidth: 320 }}
          />
          <span className={styles.muted}>{bindings[kind].length} selected</span>
        </div>
        {kind === "skills" && (
          <div style={{ marginBottom: 16 }}>
            <Notice>
              Assigning a skill also grants the skill reader. Running its
              scripts still requires the run_command tool.
            </Notice>
          </div>
        )}
        {visible.length ? (
          <div className={styles.bindingList}>
            {visible.map((item) => (
              <div
                key={item.key}
                className={styles.bindingRow}
                data-disabled={!item.enabled}
              >
                <div>
                  <Check
                    checked={bindings[kind].includes(item.key)}
                    onCheckedChange={(v) => toggle(item.key, v)}
                    disabled={
                      busy ||
                      (!item.enabled && !bindings[kind].includes(item.key))
                    }
                    label={
                      <span>
                        {item.name}
                        {!item.enabled && (
                          <>
                            {" "}
                            <Tag>Disabled</Tag>
                          </>
                        )}
                      </span>
                    }
                  />
                  <p style={{ marginLeft: 25 }}>
                    {item.description}
                    {!item.enabled && bindings[kind].includes(item.key)
                      ? " Remove this disabled assignment before saving."
                      : ""}
                  </p>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <Empty title={`No ${kind} available`}>
            Check the installed resources and your search filter.
          </Empty>
        )}
      </div>
      <FormFooter pending={busy} label="Save assignments">
        <small>Applies to the next agent invocation.</small>
      </FormFooter>
    </form>
  );
}
