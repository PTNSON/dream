import assert from "node:assert/strict";
import { test } from "node:test";
import { displayPath, exposureQuery, formatScopeRules, groupDrifts, parseScopeRules, riskBand, type Drift } from "../src/lib/asm";

test("risk bands follow the backend high-risk threshold", () => {
  assert.equal(riskBand(85), "high");
  assert.equal(riskBand(70), "high");
  assert.equal(riskBand(69), "medium");
  assert.equal(riskBand(39), "low");
  assert.equal(riskBand(60, 50), "high");
});

test("exposure query sends only active filters", () => {
  const empty = { q: "  ", testStatus: "", assetType: "", tech: "", minScore: 0 };
  assert.equal(exposureQuery("7", empty, 50, 0), "target_id=7&limit=50&offset=0");
  const full = { q: " login ", testStatus: "untested", assetType: "auth_surface", tech: "Express", minScore: 70 };
  assert.equal(new URLSearchParams(exposureQuery("7", full, 50, 100)).toString(),
    "target_id=7&limit=50&offset=100&q=login&test_status=untested&asset_type=auth_surface&tech=Express&min_score=70");
});

test("scope rules round-trip and report bad lines", () => {
  const { rules, errors } = parseScopeRules("# lab\nurl http://juice:3000\n\nhost_port juice:4000\nplanet mars\nurl\nurl a b");
  assert.deepEqual(rules, [{ kind: "url", value: "http://juice:3000" }, { kind: "host_port", value: "juice:4000" }]);
  assert.equal(errors.length, 3);
  assert.match(errors[0], /^Line 5:/);
  assert.equal(formatScopeRules(rules), "url http://juice:3000\nhost_port juice:4000");
  assert.deepEqual(parseScopeRules(""), { rules: [], errors: [] }); // empty = revoke
});

test("drifts group by change, riskiest first", () => {
  const d = (id: string, change: Drift["change"], detail: Record<string, number>, identifier = `http://j/${id}`): Drift =>
    ({ id, identifier, method: "GET", change, detail });
  const groups = groupDrifts([d("1", "added", { exposure_score: 10 }), d("2", "added", { exposure_score: 85 }),
    d("3", "removed", { exposure_score: 5 }), d("4", "changed", { from: 20, to: 54 })]);
  assert.deepEqual(groups.added.map((x) => x.id), ["2", "1"]);
  assert.deepEqual([groups.removed.length, groups.changed.length], [1, 1]);
});

test("identifiers display as path plus query", () => {
  assert.equal(displayPath("http://juice:3000/rest/products/search?q"), "/rest/products/search?q");
  assert.equal(displayPath("not a url"), "not a url");
});
