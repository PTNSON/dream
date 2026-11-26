import { SkillWorkspace } from "@/components/system/skills/skill-workspace";

export const metadata = { title: "Skill — Dream" };

export default async function Page({ params }: { params: Promise<{ name: string }> }) {
  const name = decodeURIComponent((await params).name);
  return <SkillWorkspace key={name} name={name} />;
}
