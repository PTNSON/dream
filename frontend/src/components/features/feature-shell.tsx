"use client";

import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import { AppSidebar } from "../app-sidebar";
import styles from "../system/system.module.css";

const names: Record<string, string> = {
  findings: "Findings",
  traffic: "Traffic",
  "tool-executions": "Tool executions",
  "llm-recordings": "LLM recordings",
  assets: "Assets",
  workspace: "Workspace",
};

export function FeatureShell({ children }: { children: ReactNode }) {
  const path = usePathname().split("/")[1];
  return (
    <div className={styles.shell}>
      <a href="#feature-content" className={styles.skip}>
        Skip to content
      </a>
      <AppSidebar designPreview={false} collapseOnMobile />
      <div className={styles.main}>
        <header className={styles.topbar}>
          <span>Features</span>
          <span className={styles.slash}>/</span>
          <strong>{names[path] ?? "Overview"}</strong>
        </header>
        <main id="feature-content" className={styles.content}>
          {children}
        </main>
      </div>
    </div>
  );
}
