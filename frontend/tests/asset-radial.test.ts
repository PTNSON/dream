import assert from "node:assert/strict";
import { test } from "node:test";
import { radialLayout, withConnectors, type RadialItem } from "../src/lib/asset-radial";
import type { GraphEdge, GraphNode } from "../src/lib/task-graph";

const asset = (id: string, type: string, extra: Partial<GraphNode> = {}): GraphNode => ({ id, kind: "asset", state: "", type, label: id, ...extra });
const items = (nodes: GraphNode[]): RadialItem[] => nodes.map((n) => ({ id: n.id, type: n.type ?? "asset", label: n.label ?? n.id, record: n }));

test("service under both a subdomain and an IP keeps the domain branch as tree parent", () => {
  const assets = [asset("d", "root_domain"), asset("s", "subdomain"), asset("ip", "ip"), asset("svc", "service"), asset("e", "endpoint")];
  const edges: GraphEdge[] = [
    { src: "d", dst: "s", rel: "contains" },
    { src: "s", dst: "svc", rel: "contains" },
    { src: "ip", dst: "svc", rel: "contains" },
    { src: "svc", dst: "e", rel: "contains" },
  ];
  const all = withConnectors("1", assets, edges);
  const layout = radialLayout(items(all.nodes), all.edges, all.root);
  // ip is parentless → attached to the root, so svc has two parents at the same depth.
  assert.ok(layout.tree.some((e) => e.src === "s" && e.dst === "svc"));
  assert.ok(layout.cross.some((e) => e.src === "ip" && e.dst === "svc"));
  assert.equal(layout.tree.filter((e) => e.dst === "svc").length, 1);
});

test("root sits at the centre and each ring is further out", () => {
  const assets = [asset("d", "root_domain"), asset("s1", "subdomain"), asset("s2", "subdomain"), asset("e", "endpoint")];
  const edges: GraphEdge[] = [
    { src: "d", dst: "s1", rel: "contains" },
    { src: "d", dst: "s2", rel: "contains" },
    { src: "s1", dst: "e", rel: "contains" },
  ];
  const all = withConnectors("1", assets, edges);
  const layout = radialLayout(items(all.nodes), all.edges, all.root);
  assert.deepEqual(
    { x: layout.positions.get(all.root)!.x, y: layout.positions.get(all.root)!.y },
    { x: 0, y: 0 },
  );
  const dist = (id: string) => Math.hypot(layout.positions.get(id)!.x, layout.positions.get(id)!.y);
  assert.ok(dist("d") < dist("s1"));
  assert.ok(dist("s1") < dist("e"));
  assert.equal(layout.positions.get("e")!.depth, 3);
  assert.deepEqual(layout.rings.map((r) => r.type), ["root_domain", "subdomain", "endpoint"]);
});

test("layout is deterministic and every node gets a position", () => {
  const assets = Array.from({ length: 30 }, (_, i) => asset(`e${i}`, "endpoint"));
  const edges = assets.map((a) => ({ src: "svc", dst: a.id, rel: "contains" }));
  const all = withConnectors("9", [asset("svc", "service"), ...assets], edges);
  const a = radialLayout(items(all.nodes), all.edges, all.root);
  const b = radialLayout(items(all.nodes), all.edges, all.root);
  assert.equal(a.positions.size, all.nodes.length);
  assert.deepEqual([...a.positions], [...b.positions]);
});

test("company assets hang off their company connector", () => {
  const assets = [asset("d", "root_domain", { company_id: "7", company_name: "Acme" })];
  const all = withConnectors("1", assets, []);
  const layout = radialLayout(items(all.nodes), all.edges, all.root);
  assert.ok(layout.tree.some((e) => e.src === "company:7" && e.dst === "d"));
  assert.ok(layout.tree.some((e) => e.src === all.root && e.dst === "company:7"));
});
