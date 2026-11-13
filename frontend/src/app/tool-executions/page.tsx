import type { Metadata } from "next";
import { FeatureShell } from "@/components/features/feature-shell";
import { ToolExecutionsPage } from "@/components/features/tool-executions-page";
export const metadata: Metadata = { title: "Tool executions — Dream" };
export default function Page() {
  return (
    <FeatureShell>
      <ToolExecutionsPage />
    </FeatureShell>
  );
}
