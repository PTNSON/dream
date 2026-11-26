import { readFile } from "node:fs/promises";
import path from "node:path";
import { parse } from "lossless-json";
import { NextRequest, NextResponse } from "next/server";

const headers = { "Cache-Control": "no-store" };
const id = "[1-9][0-9]{0,18}";
const getPaths = new RegExp(
  `^${id}/(?:execution|summary|graph|nodes|history|agent-history|sessions|report|jobs|jobs/${id}|asset-graph|scope|assets|assets/${id}(?:/neighbors|/references)?|chat/conversations|chat/status|nodes/${id}|sessions/${id}/events|traffic(?:/${id}(?:/body)?)?|artifacts(?:/.+)?|findings/${id}/(?:evidence(?:/${id}(?:/body)?)?|retests)|chat/conversations/${id}/messages)$`,
);
const postPaths = new RegExp(
  `^${id}/(?:start|pause|resume|stop|report-jobs|scope|assets|companies|chat/conversations|chat/messages|chat/stop|findings/${id}/(?:report|retests|evidence)|traffic/resend)$`,
);
const putPaths = new RegExp(`^${id}/findings/${id}/cvss$`);
const deletePaths = new RegExp(`^${id}/(?:queue|assets/${id}|companies/${id}|scope/${id}|findings/${id}/evidence/${id})$`);

export function taskBackendPath(parts: string[], method: string) {
  const route = parts.join("/");
  if (!route && ["GET", "POST"].includes(method))
    return method === "GET" ? "/api/task-list" : "/api/tasks";
  if (
    parts.some(
      (part) => /^\d+$/.test(part) && BigInt(part) > 9223372036854775807n,
    )
  )
    return null;
  if (
    (method === "GET" && getPaths.test(route)) ||
    (method === "POST" && postPaths.test(route)) ||
    (method === "PUT" && putPaths.test(route)) ||
    (method === "DELETE" && deletePaths.test(route))
  )
    return `/api/tasks/${route}`;
  return null;
}

export function parseTaskJSON(text: string) {
  // Legacy execution responses still contain numeric bigint metadata.
  return parse(text, null, (value) =>
    /^-?\d+$/.test(value) && !Number.isSafeInteger(Number(value))
      ? value
      : Number(value),
  );
}

export async function backendToken() {
  if (process.env.DREAM_API_TOKEN) return process.env.DREAM_API_TOKEN;
  try {
    const env = await readFile(path.resolve(process.cwd(), "../.env"), "utf8");
    const value =
      env.match(/^\s*(?:export\s+)?DREAM_API_TOKEN\s*=\s*(.*?)\s*$/m)?.[1] ??
      "";
    return /^["']/.test(value)
      ? value.slice(1, value.lastIndexOf(value[0]))
      : value.replace(/\s+#.*$/, "").trim();
  } catch {
    return "";
  }
}

export async function proxyTask(request: NextRequest, parts: string[]) {
  const target = taskBackendPath(parts, request.method);
  if (!target)
    return NextResponse.json(
      { detail: "This task operation is unavailable." },
      { status: 404, headers },
    );
  const mutation = request.method !== "GET";
  // Next dev can canonicalize nextUrl to localhost while the browser uses
  // 127.0.0.1. Use the request Host for its browser-facing authority.
  const requestOrigin = request.headers.get("origin");
  const effectiveOrigin = `${request.nextUrl.protocol}//${request.headers.get("host") ?? request.nextUrl.host}`;
  if (
    mutation &&
    ((requestOrigin && requestOrigin !== effectiveOrigin) ||
      request.headers.get("sec-fetch-site") === "cross-site")
  ) {
    return NextResponse.json(
      { detail: "Open Tasks in Dream to perform this action." },
      { status: 403, headers },
    );
  }
  try {
    const secret = await backendToken();
    const origin = (
      process.env.DREAM_API_URL ??
      process.env.NEXT_PUBLIC_API_URL ??
      "http://127.0.0.1:8000"
    ).replace(/\/$/, "");
    const url = new URL(target, origin);
    for (const [key, value] of request.nextUrl.searchParams) {
      if (
        [
          "after_id",
          "limit",
          "status",
          "q",
          "kind",
          "state",
          "severity",
          "agent",
          "format",
          "download",
          "after_position",
          "node_limit",
          "edge_limit",
          "edge_cursor",
          "type",
          "direction",
          "node_id",
          "before_id",
          "latest",
          "method",
          "host", "contains", "body_contains", "resp_min", "resp_max", "page", "sort", "order",
          "side", "offset", "length", "raw",
        ].includes(key)
      )
        url.searchParams.set(key, value);
    }
    let body: string | undefined;
    if (request.method === "POST" || request.method === "PUT") {
      const text = await request.text();
      if (text.length > 230000)
        return NextResponse.json(
          { detail: "The task form is too large." },
          { status: 413, headers },
        );
      try {
        body = JSON.stringify(text ? JSON.parse(text) : {});
      } catch {
        return NextResponse.json(
          { detail: "Invalid request body." },
          { status: 400, headers },
        );
      }
    }
    const result = await fetch(url, {
      method: request.method,
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(20000),
      headers: {
        ...(secret ? { Authorization: `Bearer ${secret}` } : {}),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
    });
    if (result.ok && target.endsWith("/body") && ["true", "1"].includes(url.searchParams.get("download") ?? "")) {
      return new NextResponse(result.body, {
        status: result.status,
        headers: { ...headers, "Content-Type": "application/octet-stream", "X-Content-Type-Options": "nosniff",
          "Content-Disposition": result.headers.get("content-disposition") ?? "attachment" },
      });
    }
    const text = await result.text();
    if (!result.ok) {
      let detail = "The task operation could not be completed.";
      if (result.status === 401 || result.status === 503)
        detail = "The backend connection is not ready.";
      else if (result.status === 404) detail = "Task or record not found.";
      else if ([400, 409, 422].includes(result.status)) {
        try {
          const error = JSON.parse(text);
          detail =
            typeof error.detail === "string"
              ? error.detail
              : "Check the task form and try again.";
        } catch {
          /* Keep a readable fallback. */
        }
      }
      return NextResponse.json(
        { detail },
        {
          status: [400, 404, 409, 422].includes(result.status)
            ? result.status
            : 503,
          headers,
        },
      );
    }
    const responseHeaders: Record<string, string> = {
      ...headers,
      "Content-Type": result.headers.get("content-type") ?? "application/json",
    };
    const disposition = result.headers.get("content-disposition");
    if (disposition) responseHeaders["Content-Disposition"] = disposition;
    if (responseHeaders["Content-Type"].includes("application/json"))
      return NextResponse.json(parseTaskJSON(text), {
        status: result.status,
        headers: responseHeaders,
      });
    return new NextResponse(text, {
      status: result.status,
      headers: responseHeaders,
    });
  } catch {
    return NextResponse.json(
      {
        detail: mutation
          ? "Connection lost. Check the task state before trying again; the action may have been accepted."
          : "Dream API is unavailable. Refresh when the backend is running.",
      },
      { status: 503, headers },
    );
  }
}
