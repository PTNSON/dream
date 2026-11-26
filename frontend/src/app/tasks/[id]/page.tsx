import { notFound } from "next/navigation";
import { TaskDetail } from "@/components/tasks/task-detail";

export const metadata = { title: "Task — Dream" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[1-9]\d{0,18}$/.test(id) || BigInt(id) > 9223372036854775807n) notFound();
  return <TaskDetail key={id} id={id} />;
}
