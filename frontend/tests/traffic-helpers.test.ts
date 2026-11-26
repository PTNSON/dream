import assert from "node:assert/strict";
import { test } from "node:test";
import { displayAuthority, exactAuthority, formatBytes, parseHeaderLines, pathOf, requestHead, statusClass } from "../src/lib/traffic";

test("authority hides default ports only for display", () => {
  assert.equal(displayAuthority("juice", 3000), "juice:3000");
  assert.equal(displayAuthority("example.com", 443), "example.com");
  assert.equal(exactAuthority("example.com", 443), "example.com:443");
  assert.equal(exactAuthority("::1", 8080), "[::1]:8080");
});

test("status classes and sizes", () => {
  assert.deepEqual([200, 302, 404, 503, null].map(statusClass), ["2xx", "3xx", "4xx", "5xx", "none"]);
  assert.equal(formatBytes(0), "0 B");
  assert.equal(formatBytes(1536), "1.5 KB");
});

test("request head uses path and query only", () => {
  assert.equal(pathOf("http://juice:3000/rest/user/login?x=1"), "/rest/user/login?x=1");
  assert.equal(requestHead({ method: "GET", url: "http://h/a?b" }, { header_pairs: [["Host", "h"]] }), "GET /a?b HTTP/1.1\r\nHost: h\r\n");
});

test("header lines parse, skip comments, reject malformed", () => {
  assert.deepEqual(parseHeaderLines("Host: h\n// note\n\nX-A: 1:2"), [["Host", "h"], ["X-A", "1:2"]]);
  assert.throws(() => parseHeaderLines("no colon here"), /Malformed header line/);
});
