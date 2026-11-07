import { TaskDetail } from "@/components/tasks/task-detail";
import { notFound } from "next/navigation";
export const metadata = { title: "Task details — Dream" };
export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  if (!/^[1-9]\d{0,18}$/.test(id) || BigInt(id) > 9223372036854775807n)
    notFound();
  return <TaskDetail key={id} id={id} />;
}
