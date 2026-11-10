import type { Metadata } from "next";
import { SkillsPage } from "@/components/system/skills-page";
export const metadata: Metadata = { title: "Skills — Dream" };
export default function Page() {
  return <SkillsPage />;
}
