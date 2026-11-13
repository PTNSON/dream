import type { Metadata } from "next";
import { FeatureShell } from "@/components/features/feature-shell";
import { AssetsPage } from "@/components/features/assets-page";
export const metadata: Metadata = { title: "Assets — Dream" };
export default function Page() {
  return (
    <FeatureShell>
      <AssetsPage />
    </FeatureShell>
  );
}
