import { NextRequest, NextResponse } from "next/server";
import { backendToken, parseTaskJSON } from "./task-proxy";

const headers = { "Cache-Control": "no-store" };
const key = "[a-z][a-z0-9_-]{0,63}";
const routes: Record<string, RegExp> = {
  GET: new RegExp(
    `^(?:catalog|agents(?:/${key}(?:/prompts|/triggers)?)?|profiles|mcp|tools|skills(?:/${key}(?:/file)?)?)$`,
  ),
  POST: new RegExp(
    `^(?:agents|agents/${key}/prompt/reset|agents/${key}/triggers|mcp/${key}/discover)$`,
  ),
  PUT: new RegExp(
    `^(?:profiles|mcp|agents/${key}/(?:config|prompt|bindings|triggers/[1-9][0-9]{0,18}))$`,
  ),
  PATCH: /^tools\/[A-Za-z][A-Za-z0-9_-]{0,199}$/,
  DELETE: new RegExp(
    `^(?:(?:agents|profiles|mcp)/${key}|agents/${key}/triggers/[1-9][0-9]{0,18})$`,
  ),
};

export function systemBackendPath(parts: string[], method: string) {
  const route = parts.join("/");
  if (!routes[method]?.test(route)) return null;
  if (parts.some((p) => /^\d+$/.test(p) && BigInt(p) > 9223372036854775807n))
    return null;
  return route === "catalog" ? "/api/system/catalog" : `/api/${route}`;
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
    let body: string | undefined;
    if (["POST", "PUT", "PATCH"].includes(request.method)) {
      const raw = await request.text();
      if (raw.length > 230000)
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
    if (target.endsWith("/file") && request.nextUrl.searchParams.has("path"))
      url.searchParams.set("path", request.nextUrl.searchParams.get("path")!);
    const result = await fetch(url, {
      method: request.method,
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(65000),
      headers: {
        ...(secret ? { Authorization: `Bearer ${secret}` } : {}),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
    });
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
    return NextResponse.json(raw ? parseTaskJSON(raw) : {}, {
      status: result.status,
      headers,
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
