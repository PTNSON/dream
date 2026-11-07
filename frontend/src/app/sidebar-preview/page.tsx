import type { Metadata } from "next";
import { AppSidebar } from "@/components/app-sidebar";
import styles from "./preview.module.css";

export const metadata: Metadata = {
  title: "Dream — Sidebar preview",
  robots: { index: false, follow: false },
};

export default async function SidebarPreviewPage({
  searchParams,
}: {
  searchParams: Promise<{ collapsed?: string }>;
}) {
  const { collapsed } = await searchParams;
  return (
    <div className={styles.preview}>
      <AppSidebar initialCollapsed={collapsed === "1"} />
      <main className={styles.canvas} aria-label="Sidebar design review canvas">
        <span className={styles.label}>Sidebar preview</span>
      </main>
    </div>
  );
}
