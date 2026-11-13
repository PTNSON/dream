import type { Metadata } from "next";
import { FeatureShell } from "@/components/features/feature-shell";
import { LlmRecordingsPage } from "@/components/features/llm-recordings-page";
export const metadata: Metadata = { title: "LLM recordings — Dream" };
export default function Page() {
  return (
    <FeatureShell>
      <LlmRecordingsPage />
    </FeatureShell>
  );
}
