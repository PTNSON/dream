"use client";
import { useState, type FormEvent } from "react";
import Link from "next/link";
import { toast } from "sonner";
import { WrenchIcon } from "@phosphor-icons/react/dist/csr/Wrench";
import { PlusIcon } from "@phosphor-icons/react/dist/csr/Plus";
import { TrashIcon } from "@phosphor-icons/react/dist/csr/Trash";
import { useSystem } from "./system-context";
import { putSystem, systemRequest } from "@/lib/system-client";
import type { AgentDetail, CustomTool } from "@/lib/system-types";
import {
  Button,
  Check,
  Tag,
  Status,
  Empty,
  Field,
  Input,
  Textarea,
  Select,
  ToggleRow,
  Sheet,
  Notice,
  FormFooter,
  ErrorMessage,
  Confirm,
} from "./system-ui";
import { Card } from "../ui/card";
import styles from "./system.module.css";

type Kind = CustomTool["kind"];
const blank: CustomTool = {
  key: "",
  description: "",
  kind: "command",
  exec: {},
  input_schema: {},
  enabled: true,
};
const KIND_LABEL: Record<Kind, string> = {
  shell: "shell",
  command: "command",
  script: "script",
  http: "http",
};

function headerLines(headers: Record<string, string>): string {
  return Object.entries(headers)
    .map(([name, value]) => `${name}: ${value}`)
    .join("\n");
}
function parseHeaders(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const i = line.indexOf(":");
    if (i < 1) throw new Error("Use 'Header: value' on each header line.");
    out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}

export function CustomToolsPanel() {
  const { data, reload } = useSystem();
  const { custom_tools: list, agents } = data!;
  const [editing, setEditing] = useState<CustomTool | null>(null),
    [creating, setCreating] = useState(false),
    [busy, setBusy] = useState(false),
    [deleting, setDeleting] = useState<CustomTool | null>(null),
    [bindingBusy, setBindingBusy] = useState<string | null>(null),
    [query, setQuery] = useState("");

  const assignable = agents.filter(
    (a) => !["goals", "mainagent", "reporter"].includes(a.role),
  );
  const filtered = list.filter((t) =>
    `${t.key} ${t.description} ${t.kind}`
      .toLowerCase()
      .includes(query.toLowerCase()),
  );

  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await systemRequest(`custom-tools/${encodeURIComponent(deleting.key)}`, {
        method: "DELETE",
      });
      toast.success("Custom tool removed");
      setDeleting(null);
      await reload();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function toggleAgent(toolKey: string, agentKey: string, assign: boolean) {
    setBindingBusy(agentKey);
    try {
      const detail = await systemRequest<AgentDetail>(`agents/${agentKey}`);
      const current = detail.custom_tools.map((t) => t.key);
      const next = assign
        ? [...new Set([...current, toolKey])]
        : current.filter((k) => k !== toolKey);
      await putSystem(`agents/${agentKey}/custom-tools`, { tools: next });
      toast.success(
        `${toolKey} ${assign ? "granted to" : "revoked from"} ${agentKey}`,
      );
      await reload();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBindingBusy(null);
    }
  }

  return (
    <>
      <div className={styles.toolbar}>
        <Input
          aria-label="Search custom tools"
          placeholder="Search tools…"
          style={{ maxWidth: 300 }}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <Button
          variant="primary"
          onClick={() => {
            setEditing({ ...blank });
            setCreating(true);
          }}
        >
          <PlusIcon size={15} />
          Add tool
        </Button>
        <span>
          {filtered.length} of {list.length} tools
        </span>
      </div>
      {filtered.length ? (
        <div className={styles.grid}>
          {filtered.map((tool) => {
            const assigned = agents.filter((a) =>
              a.custom_tools.includes(tool.key),
            );
            const isShell = tool.kind === "shell";
            return (
              <Card className={styles.card} key={tool.key}>
                <button
                  className={styles.cardMain}
                  onClick={() => {
                    setEditing(tool);
                    setCreating(false);
                  }}
                >
                  <div className={styles.cardTop}>
                    <WrenchIcon className={styles.cardIcon} size={21} />
                    <div className={styles.grow}>
                      <div className={`${styles.cardName} ${styles.mono}`}>
                        {tool.key}
                      </div>
                    </div>
                    <Tag tone={isShell ? undefined : "blue"}>
                      {KIND_LABEL[tool.kind]}
                    </Tag>
                  </div>
                  <p className={styles.cardDescription}>{tool.description}</p>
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
                            void toggleAgent(tool.key, a.key, v)
                          }
                          disabled={
                            bindingBusy === a.key ||
                            (!tool.enabled &&
                              !assigned.some((x) => x.key === a.key))
                          }
                          label={a.name}
                        />
                      </span>
                    ))}
                  </div>
                </div>
                <footer className={styles.cardFooter}>
                  <Status enabled={tool.enabled} />
                  <button
                    className={styles.iconButton}
                    data-danger
                    aria-label={`Delete ${tool.key}`}
                    onClick={() => setDeleting(tool)}
                  >
                    <TrashIcon size={16} />
                  </button>
                </footer>
              </Card>
            );
          })}
        </div>
      ) : (
        <Empty title={query ? "No matching tools" : "No custom tools defined"}>
          Add a shell, command, script, or http tool to extend what agents can
          call.
        </Empty>
      )}
      <Sheet
        open={!!editing}
        onClose={() => setEditing(null)}
        title={creating ? "Add custom tool" : (editing?.key ?? "Custom tool")}
        description="Authored here and bound per agent — never written by the model, which only calls it with arguments."
        pending={busy}
      >
        {editing && (
          <ToolEditor
            key={creating ? "new" : editing.key}
            value={editing}
            creating={creating}
            busy={busy}
            setBusy={setBusy}
            onClose={() => setEditing(null)}
            existingKeys={list.map((t) => t.key)}
          />
        )}
      </Sheet>
      <Confirm
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title={`Remove ${deleting?.key ?? "tool"}?`}
        description="The tool will be unbound from every agent. Task history is preserved."
        pending={busy}
        onConfirm={() => void remove()}
        action="Remove tool"
      />
    </>
  );
}

type ToolEditorProps = {
  value: CustomTool;
  creating: boolean;
  busy: boolean;
  setBusy: (v: boolean) => void;
  onClose: () => void;
  existingKeys: string[];
};

function ToolEditor({
  value,
  creating,
  busy,
  setBusy,
  onClose,
  existingKeys,
}: ToolEditorProps) {
  const { reload, data } = useSystem();
  const exec = value.exec as Record<string, string>;
  const [key, setKey] = useState(value.key),
    [description, setDescription] = useState(value.description),
    [kind, setKind] = useState<Kind>(value.kind),
    [enabled, setEnabled] = useState(value.enabled),
    [command, setCommand] = useState(String(exec.command ?? "")),
    [code, setCode] = useState(String(exec.code ?? "")),
    [method, setMethod] = useState(String(exec.method ?? "GET")),
    [url, setUrl] = useState(String(exec.url ?? "")),
    [headers, setHeaders] = useState(
      headerLines((value.exec.headers as Record<string, string>) ?? {}),
    ),
    [body, setBody] = useState(String(exec.body ?? "")),
    [schema, setSchema] = useState(
      value.input_schema && Object.keys(value.input_schema).length
        ? JSON.stringify(value.input_schema, null, 2)
        : "",
    ),
    [error, setError] = useState<string | null>(null);
  const isShell = kind === "shell";
  const assigned = data!.agents.filter((a) => a.custom_tools.includes(value.key));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (creating && existingKeys.includes(key))
        throw new Error("This tool key already exists. Choose another key.");
      let inputSchema: Record<string, unknown> = {};
      if (!isShell && schema.trim()) {
        try {
          inputSchema = JSON.parse(schema);
        } catch {
          throw new Error("Input schema must be valid JSON.");
        }
      }
      let execSpec: Record<string, unknown> = {};
      if (kind === "command") execSpec = { command };
      else if (kind === "script") execSpec = { code };
      else if (kind === "http")
        execSpec = {
          method,
          url,
          headers: parseHeaders(headers),
          body,
        };
      await putSystem("custom-tools", {
        key,
        description,
        kind,
        exec: execSpec,
        input_schema: inputSchema,
        enabled,
      });
      toast.success(creating ? "Custom tool added" : "Custom tool saved");
      await reload();
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className={styles.editor} onSubmit={(e) => void submit(e)}>
      <div className={styles.editorBody}>
        <ErrorMessage message={error} />
        <div className={styles.formGrid}>
          <Field
            label="Tool key"
            hint={
              isShell
                ? "The CLI program's name, declared in the Bash tool's description."
                : "The tool name the model calls."
            }
          >
            <Input
              required
              pattern={isShell ? undefined : "[a-z][a-z0-9_\\-]{0,63}"}
              maxLength={isShell ? 120 : 64}
              value={key}
              disabled={!creating}
              onChange={(e) => setKey(e.target.value)}
              placeholder={isShell ? "ffuf" : "nmap_scan"}
              spellCheck={false}
            />
          </Field>
          <Field label="Type">
            <Select
              label="Custom tool type"
              value={kind}
              onValueChange={(v) => setKind(v as Kind)}
              options={[
                { value: "shell", label: "shell (Bash environment declaration)" },
                { value: "command", label: "command (shell command template)" },
                { value: "script", label: "script (Python script)" },
                { value: "http", label: "http (API request)" },
              ]}
            />
          </Field>
        </div>
        <Field
          label="Description"
          hint={
            isShell
              ? "What the CLI program is for. Appended to the Bash tool's description."
              : "What the tool does. Shown to the model."
          }
        >
          <Textarea
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder={
              isShell
                ? "directory/file brute-force (skill: web-discovery)"
                : "Run an nmap service scan against a host."
            }
            spellCheck={false}
          />
        </Field>
        {isShell ? (
          <Notice>
            A shell tool is not callable — it declares a Bash environment tool (a
            CLI program installed), and its line is appended to the Bash
            tool&apos;s description for the agents it is bound to. The flags and
            usage live in the matching skill.
          </Notice>
        ) : (
          <>
            <hr className={styles.formDivider} />
            {kind === "command" && (
              <Field
                label="Command template"
                hint="A shell command. Reference arguments as {name}; each value is shell-quoted. Runs through the Guard."
              >
                <Textarea
                  rows={3}
                  className={styles.codeEditor}
                  value={command}
                  onChange={(e) => setCommand(e.target.value)}
                  placeholder="nmap -sV -p {ports} {target}"
                  spellCheck={false}
                />
              </Field>
            )}
            {kind === "script" && (
              <Field
                label="Python code"
                hint="Reads arguments from the TOOL_PARAMS env var (JSON) and TOOL_<NAME> for each scalar. Requires shell execution."
              >
                <Textarea
                  rows={6}
                  className={styles.codeEditor}
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  placeholder={
                    "import os, json\nargs = json.loads(os.environ['TOOL_PARAMS'])\nprint(args)"
                  }
                  spellCheck={false}
                />
              </Field>
            )}
            {kind === "http" && (
              <>
                <div className={styles.formGrid}>
                  <Field label="Method">
                    <Select
                      label="HTTP method"
                      value={method}
                      onValueChange={setMethod}
                      options={[
                        "GET",
                        "POST",
                        "PUT",
                        "PATCH",
                        "DELETE",
                        "HEAD",
                      ].map((m) => ({ value: m, label: m }))}
                    />
                  </Field>
                  <Field
                    label="URL"
                    hint="Scope-checked. Reference arguments as {name}."
                  >
                    <Input
                      required
                      value={url}
                      onChange={(e) => setUrl(e.target.value)}
                      placeholder="http://target/rest/products/{id}"
                      spellCheck={false}
                    />
                  </Field>
                </div>
                <Field
                  label="Headers"
                  hint="One 'Header: value' per line. {name} is substituted."
                >
                  <Textarea
                    rows={2}
                    className={styles.codeEditor}
                    value={headers}
                    onChange={(e) => setHeaders(e.target.value)}
                    placeholder="Authorization: Bearer {token}"
                    spellCheck={false}
                  />
                </Field>
                <Field label="Body" hint="Optional. {name} is substituted.">
                  <Textarea
                    rows={2}
                    className={styles.codeEditor}
                    value={body}
                    onChange={(e) => setBody(e.target.value)}
                    placeholder={'{"q": "{query}"}'}
                    spellCheck={false}
                  />
                </Field>
              </>
            )}
            <Field
              label="Input schema (JSON)"
              hint={
                kind === "http"
                  ? "Required: a JSON Schema object naming each {placeholder} parameter."
                  : "Optional JSON Schema. Leave empty for a single free-text 'args' parameter."
              }
            >
              <Textarea
                rows={4}
                className={styles.codeEditor}
                value={schema}
                onChange={(e) => setSchema(e.target.value)}
                placeholder={
                  '{\n  "type": "object",\n  "properties": { "target": { "type": "string" } }\n}'
                }
                spellCheck={false}
              />
            </Field>
          </>
        )}
        <ToggleRow
          checked={enabled}
          onChange={setEnabled}
          label="Enable tool"
          description="Only enabled tools can be bound to agents."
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
        label={creating ? "Add tool" : "Save tool"}
      />
    </form>
  );
}
