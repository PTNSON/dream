import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { test } from "node:test";
import { NextRequest } from "next/server";
import {
  parseTaskJSON,
  proxyTask,
  taskBackendPath,
} from "../src/lib/server/task-proxy";

test("task bridge only exposes the implemented task operations", () => {
  assert.equal(taskBackendPath([], "GET"), "/api/task-list");
  assert.equal(taskBackendPath([], "POST"), "/api/tasks");
  assert.equal(
    taskBackendPath(["9007199254740993", "start"], "POST"),
    "/api/tasks/9007199254740993/start",
  );
  assert.equal(taskBackendPath(["1", "queue"], "DELETE"), "/api/tasks/1/queue");
  assert.equal(taskBackendPath(["1", "scope"], "GET"), "/api/tasks/1/scope");
  assert.equal(taskBackendPath(["1", "scope"], "POST"), "/api/tasks/1/scope");
  assert.equal(taskBackendPath(["1", "scope", "2"], "DELETE"), "/api/tasks/1/scope/2");
  assert.equal(taskBackendPath(["1", "traffic", "resend"], "POST"), "/api/tasks/1/traffic/resend");
  assert.equal(taskBackendPath(["1", "assets"], "POST"), "/api/tasks/1/assets");
  assert.equal(taskBackendPath(["1", "assets", "2"], "DELETE"), "/api/tasks/1/assets/2");
  assert.equal(taskBackendPath(["1", "companies"], "POST"), "/api/tasks/1/companies");
  assert.equal(
    taskBackendPath(["1", "jobs", "2"], "GET"),
    "/api/tasks/1/jobs/2",
  );
  for (const parts of [
    ["..", "registry"],
    ["1", "artifacts", "secret"],
    ["9223372036854775808", "start"],
    ["1", "delete"],
    ["0", "start"],
  ])
    assert.equal(taskBackendPath(parts, "POST"), null);
  assert.equal(taskBackendPath(["1", "start"], "GET"), null);
  assert.equal(taskBackendPath(['1','agent-history'],'GET'),'/api/tasks/1/agent-history');
  assert.equal(taskBackendPath(['1','agent-history'],'POST'),null);
  for (const path of [['1','summary'],['1','graph'],['1','assets','2','references'],['1','findings','2','retests']]) {
    assert.equal(taskBackendPath(path,'GET'),`/api/tasks/${path.join('/')}`);
    assert.equal(taskBackendPath(path,'DELETE'),null);
  }
});

test("legacy numeric IDs reach the UI without rounding", () => {
  const value = parseTaskJSON(
    '{"id":9007199254740993,"workers":2,"data":{"source_id":9223372036854775807}}',
  );
  assert.deepEqual(value, {
    id: "9007199254740993",
    workers: 2,
    data: { source_id: "9223372036854775807" },
  });
});

test("task bridge forwards reads and writes without exposing the internal token", async (t) => {
  const savedOrigin = process.env.DREAM_API_URL,
    savedToken = process.env.DREAM_API_TOKEN;
  let requests = 0,
    nextStatus = 200,
    received: {
      url?: string;
      method?: string;
      authorization?: string;
      body?: string;
    } = {};
  const server = createServer(async (request, response) => {
    requests++;
    let body = "";
    for await (const part of request) body += part;
    received = {
      url: request.url,
      method: request.method,
      authorization: request.headers.authorization,
      body,
    };
    response.writeHead(nextStatus, { "Content-Type": "application/json" });
    response.end(
      nextStatus === 200
        ? '{"id":9007199254740993,"execution_state":"queued"}'
        : JSON.stringify({
            detail:
              nextStatus === 409
                ? "task is paused; use Resume"
                : "private backend error",
          }),
    );
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  process.env.DREAM_API_URL = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
  process.env.DREAM_API_TOKEN = "task-proxy-test-only";
  const request = (
    path: string,
    method = "GET",
    body?: string,
    origin?: string,
  ) =>
    new NextRequest(`http://localhost:8386/api/tasks${path}`, {
      method,
      ...(body ? { body } : {}),
      headers: origin ? { origin } : undefined,
    });
  try {
    await t.test("read query allowlist and no-store", async () => {
      const result = await proxyTask(
        request("?q=login&limit=25&url=http://attacker.invalid"),
        [],
      );
      assert.equal(received.url, "/api/task-list?q=login&limit=25");
      assert.equal(received.authorization, "Bearer task-proxy-test-only");
      assert.equal(result.headers.get("cache-control"), "no-store");
      assert.deepEqual(await result.json(), {
        id: "9007199254740993",
        execution_state: "queued",
      });
      assert.equal(result.headers.get("authorization"), null);
    });
    await t.test("explicit mutation forwarded once", async () => {
      const before = requests;
      const result = await proxyTask(
        request("/1/start", "POST", '{"workers":2}', "http://localhost:8386"),
        ["1", "start"],
      );
      assert.equal(result.status, 200);
      assert.equal(requests, before + 1);
      assert.equal(received.method, "POST");
      assert.equal(received.body, '{"workers":2}');
    });
    await t.test(
      "cross-origin writes rejected before contacting backend",
      async () => {
        const before = requests;
        const result = await proxyTask(
          request("/1/start", "POST", "{}", "https://attacker.invalid"),
          ["1", "start"],
        );
        assert.equal(result.status, 403);
        assert.equal(requests, before);
      },
    );
    await t.test(
      "browser Host survives Next's internal localhost normalization",
      async () => {
        const result = await proxyTask(
          new NextRequest("http://localhost:8386/api/tasks/1/start", {
            method: "POST",
            body: "{}",
            headers: {
              host: "127.0.0.1:8386",
              origin: "http://127.0.0.1:8386",
              "sec-fetch-site": "same-origin",
            },
          }),
          ["1", "start"],
        );
        assert.equal(result.status, 200);
      },
    );
    await t.test("invalid JSON is not submitted", async () => {
      const before = requests;
      const result = await proxyTask(request("", "POST", "{"), []);
      assert.equal(result.status, 400);
      assert.equal(requests, before);
    });
    await t.test("lifecycle conflicts preserved", async () => {
      nextStatus = 409;
      const result = await proxyTask(request("/1/start", "POST", "{}"), [
        "1",
        "start",
      ]);
      assert.equal(result.status, 409);
      assert.match((await result.json()).detail, /Resume/);
    });
    await t.test(
      "authentication failures do not leak backend details",
      async () => {
        nextStatus = 401;
        const result = await proxyTask(request("/1/execution"), [
          "1",
          "execution",
        ]);
        assert.equal(result.status, 503);
        assert.doesNotMatch(
          await result.text(),
          /private backend error|task-proxy-test-only/,
        );
      },
    );
  } finally {
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
    if (savedOrigin === undefined) delete process.env.DREAM_API_URL;
    else process.env.DREAM_API_URL = savedOrigin;
    if (savedToken === undefined) delete process.env.DREAM_API_TOKEN;
    else process.env.DREAM_API_TOKEN = savedToken;
  }
});
