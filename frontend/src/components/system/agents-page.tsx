"use client";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { UserFocusIcon } from "@phosphor-icons/react/dist/csr/UserFocus";
import { BrainIcon } from "@phosphor-icons/react/dist/csr/Brain";
import { TargetIcon } from "@phosphor-icons/react/dist/csr/Target";
import { RobotIcon } from "@phosphor-icons/react/dist/csr/Robot";
import { NotePencilIcon } from "@phosphor-icons/react/dist/csr/NotePencil";
import { ArrowClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowClockwise";
import { ChatCenteredDotsIcon } from "@phosphor-icons/react/dist/csr/ChatCenteredDots";
import { PlusIcon } from "@phosphor-icons/react/dist/csr/Plus";
import { useSystem } from "./system-context";
import { systemRequest, putSystem } from "@/lib/system-client";
import type { AgentSummary } from "@/lib/system-types";
import {
  PageHeading,
  Refresh,
  Tag,
  Empty,
  Input,
  Field,
  Textarea,
  Sheet,
  FormFooter,
  ErrorMessage,
  Toggle,
  Select,
} from "./system-ui";
import { Button } from "./system-ui";
import { AgentEditor } from "./agent-editor";
import { agentLabel, configBody, descriptions } from "./agent-utils";
import { Card } from "../ui/card";
import styles from "./system.module.css";
function AgentIcon({ role }: { role: string }) {
  const Icon =
    (
      {
        mainagent: ChatCenteredDotsIcon,
        goals: TargetIcon,
        planner: BrainIcon,
        worker: RobotIcon,
        reporter: NotePencilIcon,
        retester: ArrowClockwiseIcon,
      } as Record<string, typeof UserFocusIcon>
    )[role] ?? UserFocusIcon;
  return <Icon size={21} className={styles.cardIcon} />;
}
export function AgentsPage() {
  const { data, loading, reload } = useSystem();
  const { agents, profiles, runtime } = data!;
  const [editing, setEditing] = useState<string | null>(null),
    [creating, setCreating] = useState(false),
    [busy, setBusy] = useState(false),
    [query, setQuery] = useState(""),
    [kind, setKind] = useState("all");
  const filtered = agents
    .filter(
      (a) =>
        (kind === "all" || (kind === "builtin" ? a.builtin : !a.builtin)) &&
        `${agentLabel(a)} ${a.key} ${a.description}`
          .toLowerCase()
          .includes(query.toLowerCase()),
    )
    .sort((a, b) => {
      const order = [
        "mainagent",
        "goals",
        "planner",
        "worker",
        "reporter",
        "retester",
      ];
      return (
        (order.includes(a.key) ? order.indexOf(a.key) : 9) -
        (order.includes(b.key) ? order.indexOf(b.key) : 9)
      );
    });
  async function toggle(a: AgentSummary, enabled: boolean) {
    setBusy(true);
    try {
      await putSystem(`agents/${a.key}/config`, { ...configBody(a), enabled });
      toast.success(`${agentLabel(a)} ${enabled ? "enabled" : "disabled"}`);
      await reload();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeading
        title="Agent"
        description="Configure agent behavior, model profiles and access to tools, MCP and skills."
      >
        <Refresh onClick={() => void reload()} busy={loading} />
        <Button variant="primary" onClick={() => setCreating(true)}>
          <PlusIcon size={15} />
          New agent
        </Button>
      </PageHeading>
      <div className={styles.toolbar}>
        <Input
          aria-label="Search agents"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search agents…"
          style={{ maxWidth: 300 }}
        />
        <Select
          label="Agent type"
          value={kind}
          onValueChange={setKind}
          options={[
            { value: "all", label: "All agents" },
            { value: "builtin", label: "Built-in agents" },
            { value: "custom", label: "Custom agents" },
          ]}
        />
        <span>
          {agents.filter((a) => a.builtin).length} built-in ·{" "}
          {agents.filter((a) => !a.builtin).length} custom
        </span>
      </div>
      {filtered.length ? (
        <div className={styles.grid}>
          {filtered.map((a) => (
            <Card className={styles.card} key={a.key}>
              <button
                className={styles.cardMain}
                onClick={() => setEditing(a.key)}
              >
                <div className={styles.cardTop}>
                  <AgentIcon role={a.role} />
                  <div className={styles.grow}>
                    <div className={styles.cardName}>{agentLabel(a)}</div>
                    <div className={styles.cardKey}>{a.key}</div>
                  </div>
                  <Tag tone={a.builtin ? "blue" : "violet"}>
                    {a.builtin ? "Built-in" : "Custom"}
                  </Tag>
                </div>
                <p className={styles.cardDescription}>
                  {a.description ||
                    descriptions[a.role] ||
                    "Custom specialist with explicitly assigned instructions and tools."}
                </p>
                <div className={styles.cardMeta} style={{ marginTop: 16 }}>
                  <span>
                    <b>{a.tools.length}</b> tools
                  </span>
                  <span>·</span>
                  <span>
                    <b>{a.mcp_keys.length}</b> MCP
                  </span>
                  <span>·</span>
                  <span>
                    <b>{a.skills.length}</b> skills
                  </span>
                </div>
              </button>
              <footer className={styles.cardFooter}>
                <span
                  className={styles.cardMeta}
                  title={
                    a.profile_key
                      ? profiles.find((p) => p.key === a.profile_key)?.model
                      : runtime.model
                  }
                >
                  {a.profile_key
                    ? (profiles.find((p) => p.key === a.profile_key)?.name ??
                      a.profile_key)
                    : "Environment default"}
                </span>
                <Toggle
                  checked={a.enabled}
                  onChange={(v) => void toggle(a, v)}
                  label={`Enable ${agentLabel(a)}`}
                  disabled={busy}
                />
              </footer>
            </Card>
          ))}
        </div>
      ) : (
        <Empty title="No matching agents">
          Try another name or agent type.
        </Empty>
      )}
      <Sheet
        open={creating}
        onClose={() => setCreating(false)}
        title="Create agent"
        description="Add a custom specialist. Configure its prompt and resource assignments next."
        pending={busy}
      >
        {creating && (
          <CreateAgent
            pending={busy}
            setPending={setBusy}
            onCancel={() => setCreating(false)}
            onCreated={async (key) => {
              setCreating(false);
              await reload();
              setEditing(key);
            }}
            existingKeys={agents.map((a) => a.key)}
          />
        )}
      </Sheet>
      <AgentEditor agentKey={editing} onClose={() => setEditing(null)} />
    </>
  );
}
function CreateAgent({
  pending,
  setPending,
  onCreated,
  onCancel,
  existingKeys,
}: {
  pending: boolean;
  setPending: (v: boolean) => void;
  onCreated: (key: string) => Promise<void>;
  onCancel: () => void;
  existingKeys: string[];
}) {
  const [form, setForm] = useState({ key: "", name: "", description: "" }),
    [error, setError] = useState<string | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (existingKeys.includes(form.key)) {
      setError("This agent key is already in use.");
      return;
    }
    setPending(true);
    try {
      await systemRequest("agents", {
        method: "POST",
        body: JSON.stringify(form),
      });
      toast.success("Agent created");
      await onCreated(form.key);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPending(false);
    }
  }
  return (
    <form className={styles.editor} onSubmit={(e) => void submit(e)}>
      <div className={styles.editorBody}>
        <ErrorMessage message={error} />
        <Field label="Name">
          <Input
            required
            maxLength={120}
            value={form.name}
            onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
            placeholder="API specialist"
          />
        </Field>
        <Field
          label="Agent key"
          hint="A stable key using lowercase letters, numbers, hyphens or underscores."
        >
          <Input
            required
            pattern={"[a-z][a-z0-9_\\-]{0,63}"}
            maxLength={64}
            value={form.key}
            onChange={(e) => setForm((f) => ({ ...f, key: e.target.value }))}
            placeholder="api-specialist"
          />
        </Field>
        <Field label="Description">
          <Textarea
            maxLength={4000}
            value={form.description}
            onChange={(e) =>
              setForm((f) => ({ ...f, description: e.target.value }))
            }
            placeholder="What should this agent be responsible for?"
          />
        </Field>
      </div>
      <FormFooter pending={pending} label="Create agent" onCancel={onCancel} />
    </form>
  );
}
