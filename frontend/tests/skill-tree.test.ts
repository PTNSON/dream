import assert from "node:assert/strict";
import { test } from "node:test";
import { makeTree, stripFrontMatter } from "../src/lib/skill-tree";

test("files nest under folders, folders sort first", () => {
  const tree = makeTree([
    { path: "SKILL.md", size: 10, kind: "file" },
    { path: "scripts/run.py", size: 5, kind: "file" },
    { path: "docs", size: 0, kind: "directory" },
    { path: "a.md", size: 1, kind: "file" },
  ]);
  assert.deepEqual(tree.map((n) => n.label), ["docs", "scripts", "a.md", "SKILL.md"]);
  assert.equal(tree[1].children[0].path, "scripts/run.py");
  assert.equal(tree[0].children.length, 0);
});

test("front matter is removed from SKILL.md previews", () => {
  assert.equal(stripFrontMatter("---\nname: x\n---\n# Title\n"), "# Title\n");
  assert.equal(stripFrontMatter("# No front matter"), "# No front matter");
});
