import { API_BASE, getDashboard, getTasks } from "@/lib/api";
import { DashboardView } from "@/components/dashboard-view";
import { EmptyState } from "@/components/empty-state";
import type { Dashboard, TaskSummary } from "@/lib/types";

export const dynamic = "force-dynamic"; // always read fresh on first load

export default async function DashboardPage({
  searchParams,
}: {
  searchParams: Promise<{ task?: string }>;
}) {
  const sp = await searchParams;
  const taskId = sp.task ? Number(sp.task) : undefined;

  let tasks: TaskSummary[];
  try {
    tasks = await getTasks();
  } catch {
    return <EmptyState kind="down" apiBase={API_BASE} />; // API unreachable
  }

  if (tasks.length === 0) {
    return <EmptyState kind="empty" apiBase={API_BASE} />; // API up, no runs yet
  }

  let data: Dashboard;
  try {
    data = await getDashboard(taskId);
  } catch {
    return <EmptyState kind="down" apiBase={API_BASE} />;
  }

  return (
    <DashboardView
      tasks={tasks}
      initialData={data}
      initialTaskId={taskId ?? data.task.id}
    />
  );
}
