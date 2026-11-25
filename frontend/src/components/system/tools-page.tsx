"use client";
import { useState } from "react";
import Link from "next/link";
import { toast } from "sonner";
import { HammerIcon } from "@phosphor-icons/react/dist/csr/Hammer";
import { useSystem, useUsageStats } from "./system-context";
import { systemRequest } from "@/lib/system-client";
import {
  PageHeading,
  Refresh,
  Tag,
  Empty,
  Input,
  Select,
  Sheet,
  SchemaView,
  Toggle,
  ToggleRow,
  Notice,
  Button,
  EditorTabs,
} from "./system-ui";
import { CustomToolsPanel } from "./custom-tools-page";
import { Card } from "../ui/card";
import styles from "./system.module.css";
export function ToolsPage() {
  const { data, loading, reload } = useSystem();
  const { stats, reload: reloadStats } = useUsageStats();
  const { tools, agents } = data!;
  const [tab, setTab] = useState("system"),
    [query, setQuery] = useState(""),
    [role, setRole] = useState("all"),
    [page, setPage] = useState(0),
    [selected, setSelected] = useState<string | null>(null),
    [busy, setBusy] = useState<string | null>(null);
  const filtered = tools.filter(
    (t) =>
      (role === "all" || t.roles.includes(role)) &&
      `${t.name} ${t.description}`.toLowerCase().includes(query.toLowerCase()),
  );
  const tool = tools.find((t) => t.name === selected);
  const current = Math.min(
    page,
    Math.max(0, Math.ceil(filtered.length / 18) - 1),
  );
  async function toggle(name: string, enabled: boolean) {
    setBusy(name);
    try {
      await systemRequest(`tools/${name}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled }),
      });
      toast.success(`${name} ${enabled ? "enabled" : "disabled"}`);
      await reload();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  }
  return (
    <>
      <PageHeading
        title="Tool"
        description="Built-in tools and operator-defined custom tools — parameters, agent roles, and per-agent bindings."
      >
        <Refresh
          onClick={() => {
            void reload();
            void reloadStats();
          }}
          busy={loading}
        />
      </PageHeading>
      <EditorTabs
        value={tab}
        onChange={setTab}
        label="Tool catalog"
        tabs={[
          {
            key: "system",
            label: "Built-in",
            content: (
              <>
      <div className={styles.toolbar}>
        <Input
          aria-label="Search tools"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setPage(0);
          }}
          placeholder="Search names or descriptions…"
          style={{ maxWidth: 300 }}
        />
        <Select
          label="Filter tools by role"
          value={role}
          onValueChange={(v) => {
            setRole(v);
            setPage(0);
          }}
          options={[
            { value: "all", label: "All agent roles" },
            ...Array.from(new Set(tools.flatMap((t) => t.roles)))
              .sort()
              .map((value) => ({ value, label: value })),
          ]}
        />
        <span>
          {filtered.length} of {tools.length} tools
        </span>
      </div>
      {filtered.length ? (
        <>
          <div className={styles.grid}>
            {filtered.slice(current * 18, (current + 1) * 18).map((t) => {
              const usage = stats?.tools.find((u) => u.name === t.name);
              return (
                <Card className={styles.card} key={t.name}>
                  <button
                    className={styles.cardMain}
                    onClick={() => setSelected(t.name)}
                  >
                    <div className={styles.cardTop}>
                      <HammerIcon size={19} className={styles.cardIcon} />
                      <div className={`${styles.cardName} ${styles.mono}`}>
                        {t.name}
                      </div>
                    </div>
                    <p className={styles.cardDescription}>{t.description}</p>
                    <div className={styles.cardMeta} style={{ marginTop: 14 }}>
                      {t.roles.map((r) => (
                        <Tag key={r}>{r}</Tag>
                      ))}
                    </div>
                  </button>
                  <footer className={styles.cardFooter}>
                    <span className={styles.muted}>
                      <b>{usage?.calls ?? 0}</b> calls ·{" "}
                      {agents.filter((a) => a.tools.includes(t.name)).length}{" "}
                      agents assigned
                    </span>
                    <Toggle
                      checked={t.enabled}
                      onChange={(v) => void toggle(t.name, v)}
                      label={`Enable ${t.name}`}
                      disabled={!!busy}
                    />
                  </footer>
                </Card>
              );
            })}
          </div>
          <div
            className={styles.tableFooter}
            style={{ borderTop: 0, padding: "18px 0" }}
          >
            <span>
              {current * 18 + 1}–{Math.min((current + 1) * 18, filtered.length)}{" "}
              of {filtered.length} tools
            </span>
            <div className={styles.actions}>
              <Button disabled={!current} onClick={() => setPage(current - 1)}>
                Previous
              </Button>
              <Button
                disabled={(current + 1) * 18 >= filtered.length}
                onClick={() => setPage(current + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </>
      ) : (
        <Empty title="No matching tools">
          Try a different name or agent role.
        </Empty>
      )}
              </>
            ),
          },
          {
            key: "custom",
            label: "Custom",
            content: <CustomToolsPanel />,
          },
        ]}
      />
      <Sheet
        open={!!tool}
        onClose={() => setSelected(null)}
        title={tool?.name ?? "Tool details"}
        description="The schema supplied to the model when this tool is available."
      >
        {tool && (
          <div className={styles.editorBody}>
            <p
              style={{ margin: "0 0 20px", lineHeight: 1.8, color: "#5d6b75" }}
            >
              {tool.description}
            </p>
            <p className={styles.muted} style={{ marginTop: -12 }}>
              <b>
                {stats?.tools.find((u) => u.name === tool.name)?.calls ?? 0}
              </b>{" "}
              total calls · Last call{" "}
              {(() => {
                const last =
                  stats?.tools.find((u) => u.name === tool.name)?.last_call ??
                  null;
                return last
                  ? new Date(last).toLocaleString([], {
                      month: "2-digit",
                      day: "2-digit",
                      hour: "numeric",
                      minute: "2-digit",
                    })
                  : "—";
              })()}
            </p>
            <ToggleRow
              checked={tool.enabled}
              onChange={(v) => void toggle(tool.name, v)}
              label="Enable tool globally"
              description="Applies to new agent invocations. Agent assignments are preserved."
            />
            <hr className={styles.formDivider} />
            <h3 className={styles.formSection}>Available to roles</h3>
            <div className={styles.actions}>
              {tool.roles.map((r) => (
                <Tag key={r}>{r}</Tag>
              ))}
            </div>
            <h3 className={styles.formSection} style={{ marginTop: 24 }}>
              Assigned agents
            </h3>
            <p className={styles.muted}>
              {agents
                .filter((a) => a.tools.includes(tool.name))
                .map((a) => a.name)
                .join(", ") || "Not assigned"}
            </p>
            <Link href="/system/agents" className={styles.textButton}>
              Manage agent assignments ↗
            </Link>
            <hr className={styles.formDivider} />
            <SchemaView schema={tool.input_schema} />
            <Notice>
              Built-in tool handlers and parameter schemas are maintained in the
              backend. Connect external tool servers in MCP.
            </Notice>
          </div>
        )}
      </Sheet>
    </>
  );
}
