"use client";
import { useState, type FormEvent } from "react";
import Link from "next/link";
import { toast } from "sonner";
import { CpuIcon } from "@phosphor-icons/react/dist/csr/Cpu";
import { PlusIcon } from "@phosphor-icons/react/dist/csr/Plus";
import { PencilSimpleIcon } from "@phosphor-icons/react/dist/csr/PencilSimple";
import { TrashIcon } from "@phosphor-icons/react/dist/csr/Trash";
import { useSystem } from "./system-context";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { ModelProfile } from "@/lib/system-types";
import {
  Button,
  PageHeading,
  Refresh,
  Tag,
  Status,
  Empty,
  Field,
  Input,
  Select,
  ToggleRow,
  Sheet,
  FormFooter,
  ErrorMessage,
  DataTable,
  Confirm,
} from "./system-ui";
import styles from "./system.module.css";
const blank: ModelProfile = {
  key: "",
  name: "",
  model: "",
  base_url: "",
  api_key_env: "",
  max_tokens: 8192,
  retries: 2,
  reasoning_effort: "",
  enabled: true,
};
export function LLMPage() {
  const { data, loading, reload } = useSystem();
  const { runtime, profiles, agents } = data!;
  const [editing, setEditing] = useState<ModelProfile | null>(null),
    [creating, setCreating] = useState(false),
    [deleting, setDeleting] = useState<ModelProfile | null>(null),
    [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await systemRequest(`profiles/${deleting.key}`, { method: "DELETE" });
      setDeleting(null);
      toast.success("Model profile deleted");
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
        title="LLM"
        description="Model profiles and the default connection used by your agents."
      >
        <Refresh onClick={() => void reload()} busy={loading} />
        <Button
          variant="primary"
          onClick={() => {
            setEditing({ ...blank });
            setCreating(true);
          }}
        >
          <PlusIcon size={15} />
          Add profile
        </Button>
      </PageHeading>
      <section className={styles.runtime} aria-label="Default model connection">
        <div className={styles.runtimeHead}>
          <CpuIcon size={21} />
          <div>
            <h2>Environment default</h2>
            <p>Used when an agent has no model profile assigned.</p>
          </div>
          <div className={styles.actions}>
            <Tag tone="blue">Default</Tag>
            <Tag tone={runtime.credential_configured ? "green" : "amber"}>
              {runtime.credential_configured
                ? "Credential configured"
                : "Credential not detected"}
            </Tag>
          </div>
        </div>
        <div className={styles.runtimeMeta}>
          <span>
            <label>Model</label>
            <code>{runtime.model}</code>
          </span>
          <span>
            <label>Endpoint</label>
            {runtime.base_url || "Provider default"}
          </span>
          <span>
            <label>Output limit</label>
            {runtime.max_tokens
              ? runtime.max_tokens.toLocaleString()
              : "Unlimited"}
          </span>
          <span>
            <label>Retries</label>
            {runtime.retries}
          </span>
        </div>
      </section>
      <div className={styles.sectionHeading}>
        <h2>Model profiles</h2>
        <span>{profiles.length} configured</span>
      </div>
      {profiles.length ? (
        <>
          <div className={styles.toolbar}>
            <Input
              aria-label="Search model profiles"
              placeholder="Search profiles or models…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              style={{ maxWidth: 300 }}
            />
            <span>
              Assign profiles in{" "}
              <Link href="/system/agents" className={styles.textButton}>
                Agent settings ↗
              </Link>
            </span>
          </div>
          <DataTable
            label="Model profiles"
            rows={profiles.filter((p) =>
              `${p.name} ${p.key} ${p.model}`
                .toLowerCase()
                .includes(query.toLowerCase()),
            )}
            columns={[
              {
                accessorKey: "name",
                header: "Profile",
                cell: ({ row }) => (
                  <button
                    className={styles.textButton}
                    onClick={() => {
                      setEditing(row.original);
                      setCreating(false);
                    }}
                  >
                    <span className={styles.rowName}>{row.original.name}</span>
                    <span className={styles.rowSecondary}>
                      {row.original.key}
                    </span>
                  </button>
                ),
              },
              {
                accessorKey: "model",
                header: "Model",
                cell: ({ row }) => (
                  <>
                    <code className={styles.mono}>{row.original.model}</code>
                    <span className={styles.rowSecondary}>
                      {row.original.base_url || "Provider default"}
                    </span>
                  </>
                ),
              },
              {
                id: "credential",
                header: "Credential",
                cell: ({ row }) => (
                  <>
                    <Tag tone={row.original.credential_configured ? "green" : "amber"}>
                      {row.original.credential_configured
                        ? "Configured"
                        : "Not detected"}
                    </Tag>
                    <span className={styles.rowSecondary}>
                      {row.original.api_key_env || "Provider environment"}
                    </span>
                  </>
                ),
              },
              {
                id: "agents",
                header: "Assigned agents",
                cell: ({ row }) =>
                  agents
                    .filter((a) => a.profile_key === row.original.key)
                    .map((a) => a.name)
                    .join(", ") || "—",
              },
              {
                accessorKey: "enabled",
                header: "Status",
                cell: ({ row }) => <Status enabled={row.original.enabled} />,
              },
              {
                id: "actions",
                header: "",
                cell: ({ row }) => (
                  <div className={styles.inlineActions}>
                    <button
                      className={styles.iconButton}
                      aria-label={`Edit ${row.original.name}`}
                      onClick={() => {
                        setEditing(row.original);
                        setCreating(false);
                      }}
                    >
                      <PencilSimpleIcon size={16} />
                    </button>
                    <button
                      className={styles.iconButton}
                      data-danger
                      aria-label={`Delete ${row.original.name}`}
                      onClick={() => setDeleting(row.original)}
                    >
                      <TrashIcon size={16} />
                    </button>
                  </div>
                ),
              },
            ]}
          />
        </>
      ) : (
        <Empty title="No model profiles yet">
          Your agents currently use the environment default. Add a profile to
          give an agent its own model and request settings.
        </Empty>
      )}
      <Sheet
        open={!!editing}
        onClose={() => setEditing(null)}
        title={
          creating ? "Add model profile" : `Edit ${editing?.name ?? "profile"}`
        }
        description="Save a reusable connection, then assign it to an agent."
        pending={busy}
      >
        {editing && (
          <ProfileForm
            key={creating ? "new" : editing.key}
            value={editing}
            creating={creating}
            pending={busy}
            setPending={setBusy}
            onDone={async () => {
              setEditing(null);
              await reload();
            }}
            onCancel={() => setEditing(null)}
            existingKeys={profiles.map((p) => p.key)}
          />
        )}
      </Sheet>
      <Confirm
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title={`Delete ${deleting?.name ?? "profile"}?`}
        description="Unassign the profile from agents and conversations first. A referenced profile cannot be deleted. Existing task history is preserved."
        pending={busy}
        onConfirm={() => void remove()}
      />
    </>
  );
}
function ProfileForm({
  value,
  creating,
  pending,
  setPending,
  onDone,
  onCancel,
  existingKeys,
}: {
  value: ModelProfile;
  creating: boolean;
  pending: boolean;
  setPending: (v: boolean) => void;
  onDone: () => Promise<void>;
  onCancel: () => void;
  existingKeys: string[];
}) {
  const [form, setForm] = useState(value),
    [error, setError] = useState<string | null>(null);
  const set = <K extends keyof ModelProfile>(key: K, value: ModelProfile[K]) =>
    setForm((f) => ({ ...f, [key]: value }));
  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (creating && existingKeys.includes(form.key)) {
      setError("This profile key already exists. Choose another key.");
      return;
    }
    setPending(true);
    try {
      const { revision, credential_configured, ...body } = form;
      await putSystem("profiles", body);
      toast.success(creating ? "Model profile added" : "Model profile saved");
      await onDone();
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
        <div className={styles.formGrid}>
          <Field label="Profile name">
            <Input
              required
              maxLength={120}
              value={form.name}
              onChange={(e) => set("name", e.target.value)}
              placeholder="DeepSeek"
            />
          </Field>
          <Field
            label="Profile key"
            hint="Lowercase letters, numbers, hyphens or underscores."
          >
            <Input
              required
              pattern={"[a-z][a-z0-9_\\-]{0,63}"}
              maxLength={64}
              disabled={!creating}
              value={form.key}
              onChange={(e) => set("key", e.target.value)}
              placeholder="deepseek"
            />
          </Field>
        </div>
        <hr className={styles.formDivider} />
        <Field
          label="Model"
          hint="Provider and model ID, such as openai:deepseek-chat or anthropic:claude-sonnet-4-5."
        >
          <Input
            required
            maxLength={200}
            value={form.model}
            onChange={(e) => set("model", e.target.value)}
            placeholder="openai:deepseek-chat"
          />
        </Field>
        <Field
          label="Base URL"
          hint="Leave empty to use the provider endpoint."
        >
          <Input
            type="url"
            value={form.base_url}
            onChange={(e) => set("base_url", e.target.value)}
            placeholder="https://api.deepseek.com"
          />
        </Field>
        <Field
          label="API key environment variable"
          hint="Enter the name of a variable available in the backend, such as DREAM_LLM_API_KEY. The secret stays on the server."
        >
          <Input
            pattern="[A-Z_][A-Z0-9_]*"
            value={form.api_key_env}
            onChange={(e) => set("api_key_env", e.target.value)}
            placeholder="DREAM_LLM_API_KEY"
            autoComplete="off"
            spellCheck={false}
          />
        </Field>
        <div className={styles.formGrid}>
          <Field label="Maximum output tokens">
            <Input
              type="number"
              min={1}
              max={1000000}
              required
              value={form.max_tokens}
              onChange={(e) => set("max_tokens", Number(e.target.value))}
            />
          </Field>
          <Field label="Retries per request">
            <Input
              type="number"
              min={0}
              max={10}
              required
              value={form.retries}
              onChange={(e) => set("retries", Number(e.target.value))}
            />
          </Field>
        </div>
        <div style={{ marginTop: 20 }}>
          <Field
            label="Reasoning effort"
            hint="Only set this for a model that supports the selected value."
          >
            <Select
              label="Reasoning effort"
              value={form.reasoning_effort || "default"}
              onValueChange={(v) =>
                set("reasoning_effort", v === "default" ? "" : v)
              }
              options={[
                { value: "default", label: "Provider default" },
                ...["low", "medium", "high", "xhigh", "max"].map((value) => ({
                  value,
                  label: value,
                })),
              ]}
            />
          </Field>
        </div>
        <ToggleRow
          checked={form.enabled}
          onChange={(v) => set("enabled", v)}
          label="Enable profile"
          description="Disabled profiles cannot be used by agents."
        />
      </div>
      <FormFooter
        pending={pending}
        onCancel={onCancel}
        label={creating ? "Add profile" : "Save profile"}
      />
    </form>
  );
}
