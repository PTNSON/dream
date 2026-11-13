import type { Metadata } from "next";
import { FeatureShell } from "@/components/features/feature-shell";
import { TrafficPage } from "@/components/features/traffic-page";
export const metadata: Metadata = { title: "Traffic — Dream" };
export default function Page() {
  return (
    <FeatureShell>
      <TrafficPage />
    </FeatureShell>
  );
}
