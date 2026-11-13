import type { Metadata } from "next";
import { SystemLogsPage } from "@/components/system/system-logs-page";
export const metadata: Metadata = { title: "System logs — Dream" };
export default function Page() {
  return <SystemLogsPage />;
}
