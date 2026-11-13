"use client";
import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import { Toaster } from "sonner";
import { AppSidebar } from "../app-sidebar";
import { SystemProvider, useSystem } from "./system-context";
import { Button, ErrorMessage } from "./system-ui";
import styles from "./system.module.css";
const names: Record<string, string> = {
  llm: "LLM",
  agents: "Agent",
  mcp: "MCP",
  skills: "Skills",
  tools: "Tool",
  notifications: "Notifications",
  interception: "Interception rules",
  blocking: "Asset blocking",
  approvals: "Approval records",
  logs: "System logs",
};
function CatalogBoundary({ children }: { children: ReactNode }) {
  const { data, error, reload } = useSystem();
  return (
    <>
      <ErrorMessage message={error} />
      {data ? (
        children
      ) : error ? (
        <Button onClick={() => void reload()}>Retry connection</Button>
      ) : (
        <p className={styles.loading} role="status">
          Loading system configuration…
        </p>
      )}
    </>
  );
}
export function SystemShell({ children }: { children: ReactNode }) {
  const path = usePathname().split("/")[2];
  return (
    <SystemProvider>
      <div className={styles.shell}>
        <a href="#system-content" className={styles.skip}>
          Skip to configuration
        </a>
        <AppSidebar designPreview={false} collapseOnMobile />
        <div className={styles.main}>
          <header className={styles.topbar}>
            <span>System</span>
            <span className={styles.slash}>/</span>
            <strong>{names[path] ?? "Configuration"}</strong>
          </header>
          <main id="system-content" className={styles.content} data-full-width={path === "skills" || undefined}>
            <CatalogBoundary>{children}</CatalogBoundary>
          </main>
        </div>
      </div>
      <Toaster
        theme="light"
        closeButton
        position="bottom-right"
        toastOptions={{
          style: {
            fontFamily: '"Segoe UI",sans-serif',
            fontSize: 13,
            borderRadius: 8,
          },
        }}
      />
    </SystemProvider>
  );
}
