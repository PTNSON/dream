import assert from "node:assert/strict";
import { test } from "node:test";
import {
  taskActions,
  taskNodeTitle,
  taskNodeSeverity,
  taskState,
  textContent,
  type Task,
} from "../src/lib/task-types";
const task = (execution_state: string | null, status = "open"): Task => ({
  id: "9007199254740993",
  goal: "Review",
  description: "",
  status,
  created_at: "2026-11-06",
  admission_state: execution_state,
  execution_state,
});
test("pause and resume reflect acknowledged lifecycle state", () => {
  assert.deepEqual(taskActions(task("running")), ["pause", "stop"]);
  assert.deepEqual(taskActions(task("pausing")), []);
  assert.deepEqual(taskActions(task("stopping")), []);
  assert.deepEqual(taskActions(task("paused")), ["resume", "stop"]);
  assert.deepEqual(taskActions(task("queued")), ["queue"]);
  assert.deepEqual(taskActions(task("draft")), ["start"]);
  assert.equal(taskState(task(null)), "ready");
});
test("terminal task results take precedence over stale execution state", () => {
  for (const status of [
    "achieved",
    "stopped",
    "failed",
    "timeout",
    "stalled",
  ]) {
    assert.equal(taskState(task("running", status)), status);
    assert.deepEqual(taskActions(task("paused", status)), []);
  }
});
test("chat content blocks only render recorded text", () => {
  assert.equal(
    textContent([
      { type: "text", text: "Recorded reply" },
      { type: "image", url: "https://example.invalid/pixel" },
    ]),
    "Recorded reply",
  );
  assert.equal(textContent({ reasoning: "not a recorded reply" }), "");
});

test("node list labels render without a detail payload", () => {
  assert.equal(
    taskNodeTitle({
      id: "2",
      kind: "goal",
      state: "open",
      label: "Verify authorization",
      severity: null,
    }),
    "Verify authorization",
  );
  assert.equal(
    taskNodeSeverity({
      id: "41",
      kind: "finding",
      state: "confirmed",
      label: "Access control",
      severity: "high",
    }),
    "high",
  );
  assert.equal(
    taskNodeTitle({ id: "2", kind: "goal", state: "open", payload: null }),
    "goal #2",
  );
  assert.equal(
    taskNodeTitle({
      id: "2",
      kind: "goal",
      state: "open",
      payload: { text: "Saved goal" },
    }),
    "Saved goal",
  );
});
