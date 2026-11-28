import { NextRequest, NextResponse } from "next/server";
import { backendToken, parseTaskJSON } from "./task-proxy";

const headers = { "Cache-Control": "no-store" };
const key = "[a-z][a-z0-9_-]{0,63}";
// Custom-tool keys are looser than agent keys: shell hints are display labels (dots, mixed
// case, up to 120 chars). Used only where a tool key sits in the URL path (delete).
const toolKey = "[A-Za-z][A-Za-z0-9_.-]{0,119}";
const id = "[1-9][0-9]{0,18}";
const maxSkillArchive = 10 * 1024 * 1024;
const routes: Record<string, RegExp> = {
  GET: new RegExp(
    `^(?:traffic(?:/hosts|/export)?|catalog|stats|agents(?:/${key}(?:/prompts|/triggers)?)?|profiles|mcp|tools|custom-tools|skills(?:/${key}(?:/file|/usage)?)?|asm/(?:profiles|exposures|targets(?:/${id}(?:/summary|/snapshots|/drifts)?)?)|findings(?:/(?:meta|groups|export|${id}))?|events/(?:history|cursor)|intercept/(?:scope|rules|approvals(?:/(?:history|pending|${id}))?)|notifications/(?:settings|deliveries))$`,
  ),
  POST: new RegExp(
    `^(?:agents|agents/${key}/prompt/reset|agents/${key}/triggers|mcp/${key}/discover|skills(?:/upload|/${key}/(?:file|directory))?|asm/targets(?:/${id}/scans)?|intercept/(?:rules|approvals/${id}/decide))$`,
  ),
  PUT: new RegExp(
    `^(?:profiles|mcp|custom-tools|agents/${key}/(?:config|prompt|bindings|custom-tools|triggers/${id})|skills/${key}/(?:file|meta|visibility)|intercept/(?:scope|rules/${id})|asm/targets/${id}|notifications/settings)$`,
  ),
  PATCH: new RegExp(`^(?:tools/[A-Za-z][A-Za-z0-9_-]{0,199}|intercept/rules/${id}|asm/exposures/${id})$`),
  DELETE: new RegExp(
    `^(?:traffic/hosts|(?:agents|profiles|mcp)/${key}|custom-tools/${toolKey}|skills/${key}(?:/file)?|agents/${key}/triggers/${id}|intercept/rules/${id}|asm/targets/${id})$`,
  ),
};

export function systemBackendPath(parts: string[], method: string) {
  const route = parts.join("/");
  if (!routes[method]?.test(route)) return null;
  if (parts.some((p) => /^\d+$/.test(p) && BigInt(p) > 9223372036854775807n))
    return null;
  return route === "catalog" ? "/api/system/catalog" : `/api/${route}`;
}

async function readSkillArchive(request: NextRequest) {
  const reader = request.body?.getReader();
  if (!reader) return new Uint8Array();
  const chunks: Uint8Array[] = [];
  let size = 0;
  while (true) {
    const { value, done } = await reader.read();
    if (done) return new Uint8Array(Buffer.concat(chunks, size));
    size += value.byteLength;
    if (size > maxSkillArchive) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
}

export async function proxySystem(request: NextRequest, parts: string[]) {
  const target = systemBackendPath(parts, request.method);
  if (!target)
    return NextResponse.json(
      { detail: "System operation not found." },
      { status: 404, headers },
    );
  const mutation = request.method !== "GET";
  const origin = `${request.nextUrl.protocol}//${request.headers.get("host") ?? request.nextUrl.host}`;
  if (
    mutation &&
    ((request.headers.get("origin") &&
      request.headers.get("origin") !== origin) ||
      request.headers.get("sec-fetch-site") === "cross-site")
  )
    return NextResponse.json(
      { detail: "Open System in Dream to change this configuration." },
      { status: 403, headers },
    );
  try {
    const zipUpload = target === "/api/skills/upload" && request.method === "POST";
    const skillFileWrite = request.method === "PUT" && parts[0] === "skills" && parts[2] === "file";
    let body: string | Uint8Array<ArrayBuffer> | undefined;
    if (zipUpload) {
      if (request.headers.get("content-type") !== "application/zip")
        return NextResponse.json({ detail: "Choose a .zip archive." }, { status: 415, headers });
      const archive = await readSkillArchive(request);
      if (!archive)
        return NextResponse.json({ detail: "Archive exceeds 10 MiB." }, { status: 413, headers });
      body = archive;
    } else if (["POST", "PUT", "PATCH"].includes(request.method) || (request.method === "DELETE" && parts[0] === "traffic")) {
      const raw = await request.text();
      if (raw.length > (skillFileWrite ? 1_210_000 : 230000))
        return NextResponse.json(
          { detail: "Configuration exceeds the size limit." },
          { status: 413, headers },
        );
      try {
        body = JSON.stringify(raw ? JSON.parse(raw) : {});
      } catch {
        return NextResponse.json(
          { detail: "Invalid JSON configuration." },
          { status: 400, headers },
        );
      }
    }
    const secret = await backendToken();
    const backend = (
      process.env.DREAM_API_URL ?? "http://127.0.0.1:8000"
    ).replace(/\/$/, "");
    const url = new URL(target, backend);
    if (parts[0] === "traffic" && request.method === "DELETE") {
      const taskId = request.nextUrl.searchParams.get("task_id");
      if (taskId) url.searchParams.set("task_id", taskId);
    }
    if (zipUpload) {
      for (const key of ["filename", "overwrite"]) {
        const value = request.nextUrl.searchParams.get(key);
        if (value) url.searchParams.set(key, value);
      }
    } else if (request.method === "DELETE" && parts[0] === "skills" && parts[2] === "file") {
      const path = request.nextUrl.searchParams.get("path");
      if (path) url.searchParams.set("path", path);
    }
    if (request.method === "GET")
      for (const [key, value] of request.nextUrl.searchParams) {
        if (
          [
            "path",
            "type",
            "q",
            "status",
            "state",
            "severity",
            "category",
            "task_id",
            "exposure_id",
            "unlinked",
            "order",
            "page",
            "event",
            "after_id",
            "before_id",
            "latest",
            "limit",
            "node_limit",
            "edge_limit",
            "edge_cursor",
            "direction",
            "days",
            "host", "contains", "body_contains", "method", "resp_min", "resp_max", "sort",
            "target_id", "test_status", "asset_type", "min_score", "tech", "offset", "snapshot_id", "has_signal",
          ].includes(key)
        )
          url.searchParams.set(key, value);
      }
    const result = await fetch(url, {
      method: request.method,
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(65000),
      headers: {
        ...(secret ? { Authorization: `Bearer ${secret}` } : {}),
        ...(body ? { "Content-Type": zipUpload ? "application/zip" : "application/json" } : {}),
      },
    });
    if (result.ok && target === "/api/traffic/export") {
      return new NextResponse(result.body, {
        status: result.status,
        headers: { ...headers, "Content-Type": "application/json", "X-Content-Type-Options": "nosniff",
          "Content-Disposition": result.headers.get("content-disposition") ?? 'attachment; filename="dream-traffic.har"' },
      });
    }
    const raw = await result.text();
    if (!result.ok) {
      let detail = "Could not complete this configuration change.";
      try {
        const error = JSON.parse(raw);
        if (typeof error.detail === "string") detail = error.detail;
        else if (Array.isArray(error.detail))
          detail = error.detail
            .map(
              (e: { loc: string[]; msg: string }) =>
                `${e.loc.filter((x) => x !== "body").join(".")}: ${e.msg}`,
            )
            .join("; ");
      } catch {
        /* Keep a readable fallback without proxy internals. */
      }
      if ([401, 503].includes(result.status))
        detail =
          "The backend connection is not ready. Check the Dream services.";
      return NextResponse.json(
        { detail },
        {
          status: [400, 404, 409, 413, 415, 422, 502].includes(result.status)
            ? result.status
            : 503,
          headers,
        },
      );
    }
    const disposition = result.headers.get("content-disposition");
    return NextResponse.json(raw ? parseTaskJSON(raw) : {}, {
      status: result.status,
      headers: { ...headers, ...(disposition ? { "Content-Disposition": disposition } : {}) },
    });
  } catch {
    return NextResponse.json(
      {
        detail: mutation
          ? "Connection lost. Refresh to check whether the configuration was saved before trying again."
          : "Dream API is unavailable. Refresh when the backend is running.",
      },
      { status: 503, headers },
    );
  }
}
