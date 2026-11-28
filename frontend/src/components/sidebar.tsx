"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowDownUp, BookOpen, Bot, ListChecks, PanelLeftClose, PanelLeftOpen, Plug, Radar, Shield, Wrench } from "lucide-react";
import { cn } from "@/lib/utils";

// Add entries here as other tabs are rebuilt.
const GROUPS = [
  {
    title: "Features",
    items: [
      { href: "/tasks", label: "Tasks", icon: ListChecks },
      { href: "/asm", label: "Attack Surface", icon: Radar },
      { href: "/traffic", label: "Traffic", icon: ArrowDownUp },
      { href: "/guard", label: "Guard", icon: Shield },
    ],
  },
  {
    title: "System",
    items: [
      { href: "/system/agents", label: "Agents", icon: Bot },
      { href: "/system/mcp", label: "MCP", icon: Plug },
      { href: "/system/skills", label: "Skills", icon: BookOpen },
      { href: "/system/tools", label: "Tools", icon: Wrench },
    ],
  },
];
const STORAGE_KEY = "dream.sidebar.collapsed";

export function Sidebar() {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);

  // Remember the choice across reloads (read after mount to avoid a hydration mismatch).
  useEffect(() => {
    setCollapsed(window.localStorage.getItem(STORAGE_KEY) === "1");
  }, []);
  const toggle = () =>
    setCollapsed((v) => {
      window.localStorage.setItem(STORAGE_KEY, v ? "0" : "1");
      return !v;
    });

  return (
    <aside className={cn("flex h-full shrink-0 flex-col border-r border-border bg-card transition-[width] duration-200", collapsed ? "w-14" : "w-52")}>
      <div className={cn("flex h-14 items-center gap-2.5 border-b border-border", collapsed ? "justify-center px-0" : "px-4")} aria-label="Dream">
        {/* v6 brand mark: dark green "D" tile with a small square badge. */}
        <span aria-hidden className="relative grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-[#253b32] text-[19px] font-bold leading-none text-white">
          D
          <span className="absolute -bottom-0.5 -right-0.5 h-2 w-2 rounded-[3px] border-2 border-white bg-[#80b99b]" />
        </span>
        {!collapsed && (
          <span className="text-[19px] font-[650] leading-6 tracking-[-0.6px]">
            Dream<span className="text-[#418d6b]">.</span>
          </span>
        )}
      </div>
      <nav className="flex-1 space-y-4 overflow-y-auto overflow-x-hidden py-3">
        {GROUPS.map((group) => (
          <div key={group.title}>
            {collapsed ? (
              <div className="mx-3 mb-1 border-t border-border first:hidden" />
            ) : (
              <p className="px-4 pb-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground/80">{group.title}</p>
            )}
            <ul className="space-y-0.5 px-2">
              {group.items.map(({ href, label, icon: Icon }) => {
                const active = pathname === href || pathname.startsWith(`${href}/`);
                return (
                  <li key={href}>
                    <Link
                      href={href}
                      title={collapsed ? label : undefined}
                      aria-label={label}
                      className={cn(
                        "flex items-center gap-2.5 rounded-md py-1.5 text-sm transition-colors",
                        collapsed ? "justify-center px-0" : "px-2.5",
                        active ? "bg-brand-subtle font-medium text-brand" : "text-muted-foreground hover:bg-accent hover:text-foreground",
                      )}
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      {!collapsed && label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <div className={cn("border-t border-border p-2", collapsed && "flex justify-center")}>
        <button
          type="button"
          onClick={toggle}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className={cn(
            "flex items-center gap-2.5 rounded-md py-1.5 text-sm text-muted-foreground hover:bg-accent hover:text-foreground",
            collapsed ? "justify-center px-2" : "w-full px-2.5",
          )}
        >
          {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          {!collapsed && "Collapse"}
        </button>
      </div>
    </aside>
  );
}
