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
    <div className={styles.shell}>
      <a className={styles.skip} href="#tasks-content">
        Skip to tasks
      </a>
      <AppSidebar designPreview={false} collapseOnMobile />
      <div className={styles.main}>
        <header className={styles.topbar}>
          <Link href="/tasks">Tasks</Link>
          {detail && (
            <>
              <span>/</span>
              <span>Task details</span>
            </>
          )}
        </header>
        <main id="tasks-content" className={styles.content}>
          {children}
        </main>
      </div>
    </div>
  );
}
