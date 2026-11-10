import type { Metadata } from "next";
import { LLMPage } from "@/components/system/llm-page";
export const metadata: Metadata = { title: "LLM — Dream" };
export default function Page() {
  return <LLMPage />;
}
