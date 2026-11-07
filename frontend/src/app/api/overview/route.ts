import { readFile } from "node:fs/promises";
import path from "node:path";
import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// The internal shared token stays on the Next.js server, never in browser code.
async function apiToken() {
  if (process.env.DREAM_API_TOKEN) return process.env.DREAM_API_TOKEN;
  try {
    const env = await readFile(path.resolve(process.cwd(), "../.env"), "utf8");
    const value = env.match(/^\s*(?:export\s+)?DREAM_API_TOKEN\s*=\s*(.*?)\s*$/m)?.[1] ?? "";
    return value.startsWith('"') || value.startsWith("'")
      ? value.slice(1, value.lastIndexOf(value[0]))
      : value.replace(/\s+#.*$/, "").trim();
  } catch {
    return "";
  }
}

export async function GET(request: NextRequest) {
  const days = request.nextUrl.searchParams.get("days") ?? "30";
  if (!["7", "30", "90", "180", "365"].includes(days)) {
    return NextResponse.json({ detail: "Choose a supported dashboard period." }, { status: 400 });
  }
  const origin = (process.env.DREAM_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
  try {
    const token = await apiToken();
    const result = await fetch(`${origin}/api/overview?days=${days}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!result.ok) {
      return NextResponse.json({
        detail: result.status === 401 || result.status === 503
          ? "The backend connection is not ready. Check the internal API configuration."
          : "The backend could not load the dashboard. Try refreshing.",
      }, { status: 503, headers: { "Cache-Control": "no-store" } });
    }
    const data = await result.json();
    if (!data.summary || !data.token_usage || !data.system || !Array.isArray(data.token_usage.models)
      || !Array.isArray(data.traffic_status) || !Array.isArray(data.recent_tasks) || !Array.isArray(data.activity)) {
      throw new Error("Invalid overview response");
    }
    return NextResponse.json(data, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ detail: "The Dream API is unavailable. Refresh once the backend is running." }, {
      status: 503, headers: { "Cache-Control": "no-store" },
    });
  }
}
