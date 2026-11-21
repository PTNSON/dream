import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { test } from "node:test";
import { NextRequest } from "next/server";
import { proxyTask, taskBackendPath } from "../src/lib/server/task-proxy";
import { proxySystem, systemBackendPath } from "../src/lib/server/system-proxy";

test("traffic bridges preserve binary downloads, filter arguments and deletion scope", async () => {
  const bytes = Buffer.from([0, 255, 254, 13, 10, 128, 65]);
  const received: { url?: string; method?: string; body?: string; auth?: string }[] = [];
  const server = createServer(async (request, response) => {
    let body = "";
    for await (const part of request) body += part;
    received.push({ url: request.url, method: request.method, body, auth: request.headers.authorization });
    if (request.url?.includes("/body")) {
      response.writeHead(200, { "Content-Type": "application/octet-stream", "Content-Disposition": 'attachment; filename="capture.bin"' });
      response.end(bytes);
    } else {
      response.writeHead(200, { "Content-Type": "application/json", "Content-Disposition": 'attachment; filename="capture.har"' });
      response.end('{"log":{"entries":[]},"deleted":1}');
    }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const previousUrl = process.env.DREAM_API_URL, previousToken = process.env.DREAM_API_TOKEN;
  process.env.DREAM_API_URL = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
  process.env.DREAM_API_TOKEN = "traffic-proxy-test-only";
  try {
    const result = await proxyTask(new NextRequest("http://localhost:8386/api/tasks/1/traffic/2/body?download=true&raw=true&side=response&offset=4&url=http://invalid"), ["1", "traffic", "2", "body"]);
    assert.deepEqual(Buffer.from(await result.arrayBuffer()), bytes);
    assert.equal(result.headers.get("content-type"), "application/octet-stream");
    assert.equal(result.headers.get("x-content-type-options"), "nosniff");
    assert.equal(result.headers.get("cache-control"), "no-store");
    assert.equal(received[0].url, "/api/tasks/1/traffic/2/body?download=true&raw=true&side=response&offset=4");
    assert.equal(received[0].auth, "Bearer traffic-proxy-test-only");

    const exported = await proxySystem(new NextRequest("http://localhost:8386/api/system/traffic/export?task_id=9007199254740993&host=example.test%3A8443&token=private"), ["traffic", "export"]);
    assert.match(exported.headers.get("content-disposition") ?? "", /capture.har/);
    assert.equal(received[1].url, "/api/traffic/export?task_id=9007199254740993&host=example.test%3A8443");
    assert.equal((await exported.json()).log.entries.length, 0);

    const deleted = await proxySystem(new NextRequest("http://localhost:8386/api/system/traffic/hosts?task_id=1", {
      method: "DELETE", body: '{"hosts":["example.test:8443"]}', headers: { Origin: "http://localhost:8386" },
    }), ["traffic", "hosts"]);
    assert.equal(deleted.status, 200);
    assert.equal(received[2].url, "/api/traffic/hosts?task_id=1");
    assert.deepEqual(JSON.parse(received[2].body!), { hosts: ["example.test:8443"] });
    const denied = await proxySystem(new NextRequest("http://localhost:8386/api/system/traffic/hosts", {
      method: "DELETE", body: '{"hosts":["example.test"]}', headers: { Origin: "http://external.invalid" },
    }), ["traffic", "hosts"]);
    assert.equal(denied.status, 403);
    assert.equal(received.length, 3);
    assert.equal(systemBackendPath(["traffic", "all"], "DELETE"), null);
    assert.equal(taskBackendPath(["1", "traffic", "2", "body"], "POST"), null);
  } finally {
    if (previousUrl === undefined) delete process.env.DREAM_API_URL; else process.env.DREAM_API_URL = previousUrl;
    if (previousToken === undefined) delete process.env.DREAM_API_TOKEN; else process.env.DREAM_API_TOKEN = previousToken;
    server.close(); await once(server, "close");
  }
});
