import { NextRequest } from "next/server";
import { proxyTask } from "@/lib/server/task-proxy";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
type Context = { params: Promise<{ path?: string[] }> };
async function handle(request: NextRequest, context: Context) {
  return proxyTask(request, (await context.params).path ?? []);
}
export { handle as GET, handle as POST, handle as PUT, handle as DELETE };
