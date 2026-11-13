import type { Metadata } from "next";
import { FeatureShell } from "@/components/features/feature-shell";
import { WorkspacePage } from "@/components/features/workspace-page";
export const metadata: Metadata = { title: "Workspace — Dream" };
export default function Page() {
  return (
    <FeatureShell>
      <WorkspacePage />
    </FeatureShell>
  );
}
