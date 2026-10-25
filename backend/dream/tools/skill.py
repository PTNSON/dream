"""The "skill" meta-tool.

With no argument it lists the skills visible to this agent; with a name it loads that skill's
instructions and tells the agent where its scripts live (to run via run_command). Loading is
logged to skill_usage. Only skills visible to the agent (skill_visibility) are offered, so an
agent sees exactly the skills bound to it — api-recon for the worker by default.
"""
from __future__ import annotations

from langchain_core.tools import StructuredTool

from ..config import CONFIG
from ..skillkit import get_registry


def make_skill_tools(store, agent_key: str, skill_names: list[str]) -> list:
    wanted = set(skill_names or [])
    visible = [s for s in get_registry(CONFIG.skills_dir) if s.name in wanted]
    if not visible:
        return []
    index = {s.name: s for s in visible}

    async def skill(name: str = "") -> dict:
        """List available skills (no name) or load one (its instructions + script directory)."""
        if not name:
            return {"available": [{"name": s.name, "description": s.description} for s in visible]}
        s = index.get(name)
        if s is None:
            return {"error": f"skill '{name}' is not available to you",
                    "available": [x.name for x in visible]}
        if store is not None:
            try:
                await store.log_skill_usage(agent_key, name)
            except Exception:  # noqa: BLE001 — usage logging is best-effort
                pass
        return {
            "name": s.name,
            "directory": s.directory,
            "instructions": s.body,
            "note": (f"Run bundled scripts with run_command, e.g. "
                     f'python "{s.directory}/scripts/<script>.py" --help'),
        }

    return [
        StructuredTool.from_function(
            coroutine=skill, name="skill",
            description="List the skills available to you, or load one by name to get its "
                        "step-by-step instructions and its bundled script directory."),
    ]
