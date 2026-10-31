"""Reporter Agent builder — no probing, shell, filesystem, or domain tools."""
from __future__ import annotations

from langgraph.prebuilt import create_react_agent

from ..llm import get_model
from ..prompts.reporter import REPORTER_SYSTEM
from ..storage import Store
from ..tools import harden
from ..tools.reporter import make_reporter_tools


def build_reporter_agent(store: Store, finding_id: int | None = None):
    return create_react_agent(
        get_model(),
        harden(make_reporter_tools(store, finding_id)),
        prompt=REPORTER_SYSTEM,
    )
