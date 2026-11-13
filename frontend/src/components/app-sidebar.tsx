"use client";

import { useEffect, useState, type CSSProperties } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { Icon } from "@phosphor-icons/react/lib";
// Individual imports avoid compiling the entire icon catalogue.
import { SquaresFourIcon } from "@phosphor-icons/react/dist/csr/SquaresFour";
import { StackIcon } from "@phosphor-icons/react/dist/csr/Stack";
import { FlagPennantIcon } from "@phosphor-icons/react/dist/csr/FlagPennant";
import { ArrowsDownUpIcon } from "@phosphor-icons/react/dist/csr/ArrowsDownUp";
import { CodeBlockIcon } from "@phosphor-icons/react/dist/csr/CodeBlock";
import { ChatCenteredDotsIcon } from "@phosphor-icons/react/dist/csr/ChatCenteredDots";
import { CubeFocusIcon } from "@phosphor-icons/react/dist/csr/CubeFocus";
import { FilesIcon } from "@phosphor-icons/react/dist/csr/Files";
import { CpuIcon } from "@phosphor-icons/react/dist/csr/Cpu";
import { UserFocusIcon } from "@phosphor-icons/react/dist/csr/UserFocus";
import { PlugsConnectedIcon } from "@phosphor-icons/react/dist/csr/PlugsConnected";
import { BookOpenTextIcon } from "@phosphor-icons/react/dist/csr/BookOpenText";
import { HammerIcon } from "@phosphor-icons/react/dist/csr/Hammer";
import { MegaphoneSimpleIcon } from "@phosphor-icons/react/dist/csr/MegaphoneSimple";
import { FadersIcon } from "@phosphor-icons/react/dist/csr/Faders";
import { HandPalmIcon } from "@phosphor-icons/react/dist/csr/HandPalm";
import { SealCheckIcon } from "@phosphor-icons/react/dist/csr/SealCheck";
import { TextColumnsIcon } from "@phosphor-icons/react/dist/csr/TextColumns";
import { SidebarSimpleIcon } from "@phosphor-icons/react/dist/csr/SidebarSimple";

import styles from "./app-sidebar.module.css";

type NavigationItem = {
  id: string;
  label: string;
  icon: Icon;
};

const groups: { label: string; items: NavigationItem[] }[] = [
  {
    label: "Features",
    items: [
      { id: "dashboard", label: "Dashboard", icon: SquaresFourIcon },
      { id: "tasks", label: "Tasks", icon: StackIcon },
      { id: "findings", label: "Findings", icon: FlagPennantIcon },
      { id: "traffic", label: "Traffic", icon: ArrowsDownUpIcon },
      { id: "tool-executions", label: "Tool executions", icon: CodeBlockIcon },
      { id: "llm-recordings", label: "LLM recordings", icon: ChatCenteredDotsIcon },
      { id: "assets", label: "Assets", icon: CubeFocusIcon },
      { id: "workspace", label: "Workspace", icon: FilesIcon },
    ],
  },
  {
    label: "System",
    items: [
      { id: "llm", label: "LLM", icon: CpuIcon },
      { id: "agents", label: "Agent", icon: UserFocusIcon },
      { id: "mcp", label: "MCP", icon: PlugsConnectedIcon },
      { id: "skills", label: "Skills", icon: BookOpenTextIcon },
      { id: "tools", label: "Tool", icon: HammerIcon },
      { id: "interception", label: "Interception rules", icon: FadersIcon },
      { id: "blocking", label: "Asset blocking", icon: HandPalmIcon },
      { id: "approvals", label: "Approval records", icon: SealCheckIcon },
      { id: "notifications", label: "Notifications", icon: MegaphoneSimpleIcon },
      { id: "logs", label: "System logs", icon: TextColumnsIcon },
    ],
  },
];

const linked: Record<string, string> = {
  dashboard: "/",
  tasks: "/tasks",
  findings: "/findings",
  traffic: "/traffic",
  "tool-executions": "/tool-executions",
  "llm-recordings": "/llm-recordings",
  assets: "/assets",
  workspace: "/workspace",
  llm: "/system/llm",
  agents: "/system/agents",
  mcp: "/system/mcp",
  skills: "/system/skills",
  tools: "/system/tools",
  notifications: "/system/notifications",
  interception: "/system/interception",
  blocking: "/system/blocking",
  approvals: "/system/approvals",
  logs: "/system/logs",
};

/** Shared navigation; the standalone preview keeps selection local. */
export function AppSidebar({ initialCollapsed = false, designPreview = true, collapseOnMobile = false }: {
  initialCollapsed?: boolean;
  designPreview?: boolean;
  collapseOnMobile?: boolean;
}) {
  const [selected, setSelected] = useState("dashboard");
  const pathname = usePathname();
  const activeItem = designPreview
    ? selected
    : pathname.startsWith("/system/")
      ? pathname.split("/")[2]
      : pathname.startsWith("/tasks")
        ? "tasks"
        : (pathname.split("/")[1] || "dashboard");
  const [collapsed, setCollapsed] = useState(initialCollapsed);
  const itemCount = groups.reduce((count, group) => count + group.items.length, 0);
  useEffect(() => {
    if (!collapseOnMobile) return;
    const media = window.matchMedia("(max-width: 760px)");
    const update = () => setCollapsed(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [collapseOnMobile]);

  return (
    <aside
      className={styles.sidebar}
      data-collapsed={collapsed}
      aria-label={designPreview ? "Dream sidebar preview" : "Dream sidebar"}
    >
      <button
          type="button"
          className={styles.collapse}
          onClick={() => setCollapsed((value) => !value)}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-expanded={!collapsed}
          aria-controls="dream-navigation"
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        >
          <SidebarSimpleIcon size={20} weight="bold" aria-hidden="true" />
      </button>
      <div className={styles.frame}>
        <div className={styles.surface}>
        <header className={styles.header}>
          <div className={styles.brand} aria-label="Dream">
            <span className={styles.mark} aria-hidden="true">D<span /></span>
            <span className={styles.wordmark}>Dream<span className={styles.brandDot}>.</span></span>
          </div>
        </header>

      <nav
        id="dream-navigation"
        className={styles.navigation}
        aria-label={designPreview ? "Sidebar design preview" : "Main navigation"}
        style={{
          "--sidebar-item-count": itemCount,
          "--sidebar-group-count": groups.length,
          "--sidebar-list-gaps": itemCount - groups.length,
        } as CSSProperties}
      >
        {groups.map((group) => (
          <div className={styles.group} key={group.label}>
            <h2 className={styles.groupTitle}>{group.label}</h2>
            <ul className={styles.list}>
              {group.items.map(({ id, label, icon: Icon }) => (
                <li key={id}>
                  {!designPreview && linked[id] ? <Link
                    href={linked[id]}
                    className={styles.item}
                    data-selected={activeItem === id}
                    aria-current={activeItem === id ? "page" : undefined}
                    aria-label={label}
                    title={label}
                  ><Icon size={20} weight="bold" aria-hidden="true" /><span className={styles.itemLabel}>{label}</span></Link> :
                  <button
                    type="button"
                    className={styles.item}
                    data-selected={activeItem === id}
                    aria-pressed={activeItem === id}
                    aria-label={label}
                    title={!designPreview && id !== "dashboard" ? `${label} — not available yet` : label}
                    disabled={!designPreview && id !== "dashboard"}
                    onClick={() => setSelected(id)}
                  >
                    <Icon size={20} weight="bold" aria-hidden="true" />
                    <span className={styles.itemLabel}>{label}</span>
                  </button>}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>

        </div>
      </div>
    </aside>
  );
}
