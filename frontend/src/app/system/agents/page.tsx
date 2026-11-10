import type { Metadata } from "next";
import { AgentsPage } from "@/components/system/agents-page";
export const metadata: Metadata = { title: "Agents — Dream" };
export default function Page() {
  return <AgentsPage />;
}
