"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { AppSidebar } from "../app-sidebar";
import styles from "./tasks.module.css";

export function TaskShell({
  children,
  detail = false,
}: {
  children: ReactNode;
  detail?: boolean;
}) {
  return (
    <div className={styles.shell} data-detail={detail || undefined}>
      <a className={styles.skip} href="#tasks-content">
        Skip to tasks
      </a>
      <AppSidebar designPreview={false} collapseOnMobile />
      <div className={styles.main}>
        {!detail && <header className={styles.topbar}><Link href="/tasks">Tasks</Link></header>}
        <main id="tasks-content" className={detail ? undefined : styles.content}>
          {children}
        </main>
      </div>
    </div>
  );
}
