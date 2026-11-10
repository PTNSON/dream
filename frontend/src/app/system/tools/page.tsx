import type { Metadata } from "next";
import { ToolsPage } from "@/components/system/tools-page";
export const metadata: Metadata = { title: "Tools — Dream" };
export default function Page() {
  return <ToolsPage />;
}
