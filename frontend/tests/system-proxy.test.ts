import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { test } from "node:test";
import { NextRequest } from "next/server";
import { proxySystem, systemBackendPath } from "../src/lib/server/system-proxy";

test("System bridge exposes allowlisted management operations", () => {
  for (const [path, method, target] of [
    ["catalog", "GET", "/api/system/catalog"],
    ["agents/worker", "GET", "/api/agents/worker"],
    ["agents/worker/prompt", "PUT", "/api/agents/worker/prompt"],
    ["agents/worker/bindings", "PUT", "/api/agents/worker/bindings"],
    ["profiles", "PUT", "/api/profiles"],
    ["profiles/example", "DELETE", "/api/profiles/example"],
    ["mcp/browser/discover", "POST", "/api/mcp/browser/discover"],
    ["skills/playwright-cli/file", "GET", "/api/skills/playwright-cli/file"],
    ["skills/playwright-cli/file", "PUT", "/api/skills/playwright-cli/file"],
    ["skills/playwright-cli/file", "DELETE", "/api/skills/playwright-cli/file"],
    ["skills/playwright-cli/directory", "POST", "/api/skills/playwright-cli/directory"],
    ["skills/playwright-cli/visibility", "PUT", "/api/skills/playwright-cli/visibility"],
    ["skills/playwright-cli/usage", "GET", "/api/skills/playwright-cli/usage"],
    ["skills/upload", "POST", "/api/skills/upload"],
    ["tools/http_request", "PATCH", "/api/tools/http_request"],
    ["asm/profiles", "GET", "/api/asm/profiles"],
    ["asm/targets", "GET", "/api/asm/targets"],
    ["asm/targets", "POST", "/api/asm/targets"],
    ["asm/targets/2", "PUT", "/api/asm/targets/2"],
    ["asm/targets/2", "DELETE", "/api/asm/targets/2"],
    ["asm/targets/2/summary", "GET", "/api/asm/targets/2/summary"],
    ["asm/targets/2/snapshots", "GET", "/api/asm/targets/2/snapshots"],
    ["asm/targets/2/drifts", "GET", "/api/asm/targets/2/drifts"],
    ["asm/targets/2/scans", "POST", "/api/asm/targets/2/scans"],
    ["asm/exposures", "GET", "/api/asm/exposures"],
    ["asm/exposures/3", "PATCH", "/api/asm/exposures/3"],
    ["intercept/rules", "GET", "/api/intercept/rules"],
    ["intercept/rules", "POST", "/api/intercept/rules"],
    ["intercept/rules/1", "PUT", "/api/intercept/rules/1"],
    ["intercept/rules/1", "PATCH", "/api/intercept/rules/1"],
    ["intercept/rules/1", "DELETE", "/api/intercept/rules/1"],
    ["intercept/approvals", "GET", "/api/intercept/approvals"],
    ["intercept/approvals/2", "GET", "/api/intercept/approvals/2"],
    ["intercept/approvals/2/decide", "POST", "/api/intercept/approvals/2/decide"],
    [
      "agents/example/triggers/9007199254740993",
      "DELETE",
      "/api/agents/example/triggers/9007199254740993",
    ],
  ])
    assert.equal(systemBackendPath(path.split("/"), method), target);
  for (const [path, method] of [
    ["../profiles", "PUT"],
    ["tasks/1/start", "POST"],
    ["skills/playwright-cli/directory", "PUT"],
    ["agents/worker/reset", "POST"],
    ["catalog", "POST"],
    ["intercept/approvals/2/decide", "GET"],
    ["intercept/rules/9223372036854775808", "PUT"],
    ["agents/example/triggers/9223372036854775808", "DELETE"],
    ["companies", "GET"],
    ["assets/2/company", "PUT"],
    ["asset-blocks", "POST"],
    ["findings/asset-tree", "GET"],
    ["asm/exposures/3", "DELETE"],
    ["asm/targets/2/scans", "GET"],
    ["asm/targets/abc", "PUT"],
  ])
    assert.equal(systemBackendPath(path.split("/"), method), null);
});

test("System bridge keeps auth server-side and rejects cross-origin writes", async (t) => {
  const savedUrl = process.env.DREAM_API_URL,
    savedToken = process.env.DREAM_API_TOKEN;
  let received = { url: "", method: "", authorization: "", body: "" },
    receivedBytes = Buffer.alloc(0),
    requests = 0,
    status = 200;
  const server = createServer(async (req, res) => {
    requests++;
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    receivedBytes = Buffer.concat(chunks);
    received = {
      url: req.url!,
      method: req.method!,
      authorization: req.headers.authorization ?? "",
      body: receivedBytes.toString(),
    };
    res.writeHead(status, { "Content-Type": "application/json" });
    res.end(
      status === 200
        ? '{"id":9007199254740993,"saved":true}'
        : JSON.stringify({
            detail:
              status === 422
                ? [
                    {
                      loc: ["body", "api_key_env"],
                      msg: "Use an environment variable name",
                    },
                  ]
                : "Profile is still referenced",
          }),
    );
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  process.env.DREAM_API_URL = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
  process.env.DREAM_API_TOKEN = "system-proxy-test-secret";
  const req = (url: string, method = "GET", body?: string, origin?: string) =>
    new NextRequest(`http://localhost:8386/api/system/${url}`, {
      method,
      ...(body ? { body } : {}),
      headers: origin ? { origin } : undefined,
    });
  try {
    await t.test("catalog route and bigint IDs", async () => {
      const r = await proxySystem(req("catalog"), ["catalog"]);
      assert.equal(received.url, "/api/system/catalog");
      assert.equal(received.authorization, "Bearer system-proxy-test-secret");
      assert.deepEqual(await r.json(), { id: "9007199254740993", saved: true });
      assert.equal(r.headers.get("cache-control"), "no-store");
    });
    await t.test("writes and skill query allowlist", async () => {
      await proxySystem(
        req("profiles", "PUT", '{"key":"test"}', "http://localhost:8386"),
        ["profiles"],
      );
      assert.equal(received.method, "PUT");
      assert.deepEqual(JSON.parse(received.body), { key: "test" });
      await proxySystem(
        req(
          "skills/playwright-cli/file?path=references%2Ftracing.md&token=ignored",
        ),
        ["skills", "playwright-cli", "file"],
      );
      assert.equal(
        received.url,
        "/api/skills/playwright-cli/file?path=references%2Ftracing.md",
      );
      await proxySystem(
        req("skills/playwright-cli/file?path=docs%2Fsample.md&overwrite=true", "DELETE"),
        ["skills", "playwright-cli", "file"],
      );
      assert.equal(received.url, "/api/skills/playwright-cli/file?path=docs%2Fsample.md");
    });
    await t.test("archive upload preserves bytes and only forwards upload options", async () => {
      const body = Uint8Array.from([80, 75, 3, 4, 0, 128, 255]);
      const upload = new NextRequest(
        "http://localhost:8386/api/system/skills/upload?filename=example&overwrite=true&token=ignored",
        { method: "POST", body, headers: { "Content-Type": "application/zip" } },
      );
      const response = await proxySystem(upload, ["skills", "upload"]);
      assert.equal(response.status, 200);
      assert.equal(received.url, "/api/skills/upload?filename=example&overwrite=true");
      assert.deepEqual(receivedBytes, Buffer.from(body));
    });
    await t.test(
      "cross-site and invalid requests never reach backend",
      async () => {
        const before = requests;
        assert.equal(
          (
            await proxySystem(
              req("profiles", "PUT", "{}", "https://foreign.invalid"),
              ["profiles"],
            )
          ).status,
          403,
        );
        assert.equal(
          (await proxySystem(req("profiles", "PUT", "{"), ["profiles"])).status,
          400,
        );
        assert.equal(
          (
            await proxySystem(
              req(
                "profiles",
                "PUT",
                JSON.stringify({ name: "x".repeat(230001) }),
              ),
              ["profiles"],
            )
          ).status,
          413,
        );
        assert.equal(requests, before);
      },
    );
    await t.test(
      "form validation and configuration conflicts are readable",
      async () => {
        status = 422;
        const invalid = await proxySystem(req("profiles", "PUT", "{}"), [
          "profiles",
        ]);
        assert.equal(invalid.status, 422);
        assert.match((await invalid.json()).detail, /api_key_env/);
        status = 409;
        const conflict = await proxySystem(req("profiles/test", "DELETE"), [
          "profiles",
          "test",
        ]);
        assert.equal(conflict.status, 409);
        assert.match((await conflict.json()).detail, /referenced/);
      },
    );
  } finally {
    if (savedUrl === undefined) delete process.env.DREAM_API_URL;
    else process.env.DREAM_API_URL = savedUrl;
    if (savedToken === undefined) delete process.env.DREAM_API_TOKEN;
    else process.env.DREAM_API_TOKEN = savedToken;
    server.close();
    await once(server, "close");
  }
});
