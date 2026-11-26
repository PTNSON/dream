import assert from "node:assert/strict";
import { test } from "node:test";
import { evaluate, parseVector, severityOf } from "../src/lib/cvss";

test("known vectors score exactly like the spec", () => {
  const cases: [string, number, string][] = [
    ["CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", 9.8, "critical"],
    ["CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N", 7.5, "high"],
    ["CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:C/C:L/I:L/A:N", 6.1, "medium"],
    ["CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:L/I:N/A:N", 3.7, "low"],
  ];
  for (const [vector, score, sev] of cases) {
    const r = evaluate(vector);
    assert.ok(r, `parsed ${vector}`);
    assert.equal(r!.score, score, vector);
    assert.equal(r!.severity, sev, vector);
  }
});

test("severity bands match CVSS 3.1", () => {
  assert.deepEqual([0, 0.1, 3.9, 4, 6.9, 7, 8.9, 9, 10].map(severityOf), ["none", "low", "low", "medium", "medium", "high", "high", "critical", "critical"]);
});

test("invalid or incomplete vectors return null", () => {
  assert.equal(parseVector(""), null);
  assert.equal(parseVector("CVSS:3.1/AV:N"), null);
  assert.equal(parseVector("CVSS:3.1/AV:X/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"), null);
  assert.equal(evaluate("not a vector"), null);
});

test("metrics parse regardless of prefix and order", () => {
  const r = evaluate("AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H");
  assert.equal(r!.score, 8.8);
  assert.equal(r!.vector, "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H");
});
