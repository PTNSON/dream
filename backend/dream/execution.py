"""Per-run tool admission. Context is inherited by asyncio tool tasks, never shared globally."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import monotonic


_SAVE_TOOLS = frozenset({
    "record_fact", "report_finding", "insert_asset", "prove_goal", "todo_write",
    "graph_overview", "node_detail", "list_facts", "list_findings", "list_assets",
    "expand_digest", "get_worker_output", "get_worker_trace", "search_worker_traces",
    "traffic_search", "traffic_get", "traffic_blob", "read_file", "write_file", "edit_file", "list_dir",
    "glob_search", "grep_search", "get_finding_detail", "update_finding_report",
    "get_finding_evidence", "bind_finding_evidence",
})


@dataclass
class RunControl:
    deadline: float | None = None
    parent: RunControl | None = None
    wrapping_up: bool = False
    stopped: bool = False
    owner_guard: object = None

    def is_stopped(self) -> bool:
        return self.stopped or (self.owner_guard is not None and not self.owner_guard()) or (self.parent is not None and self.parent.is_stopped())

    def active(self) -> bool:
        return (not self.is_stopped() and not self.wrapping_up
                and (self.deadline is None or monotonic() < self.deadline)
                and (self.parent is None or self.parent.active()))


_current: ContextVar[RunControl | None] = ContextVar("dream_run_control", default=None)


@contextmanager
def execution_scope(control: RunControl | None):
    token = _current.set(control)
    try:
        yield
    finally:
        _current.reset(token)


def actions_allowed() -> bool:
    control = _current.get()
    return control is None or control.active()


def tool_block_reason(name: str) -> str | None:
    control = _current.get()
    if control is not None:
        if control.is_stopped():
            return "This run has stopped; no further tool calls are allowed."
        if not control.active() and name not in _SAVE_TOOLS:
            return "The run budget ended. Do not start work or send requests; save existing results only."
    return None


def require_actions() -> None:
    if not actions_allowed():
        raise ValueError("The run budget ended or the run was stopped; new work is not allowed")
