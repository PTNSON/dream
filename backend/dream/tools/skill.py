"""The "skill" meta-tool.

With no argument it lists the skills visible to this agent; with a name it loads that skill's
instructions and tells the agent where its scripts live (to run via run_command). Loading is
logged to skill_usage. Only skills visible to the agent (skill_visibility) are offered, so an
agent sees exactly the skills bound to it — api-recon for the worker by default.
"""
from __future__ import annotations

from pathlib import Path
from langchain_core.tools import StructuredTool

from ..config import CONFIG
from ..skillkit import get_registry


def make_skill_tools(store, agent_key: str, skill_names: list[str], unlock=None) -> list:
    wanted = set(skill_names or [])
    visible = [s for s in get_registry(CONFIG.skills_dir) if s.name in wanted]
    if not visible:
        return []
    index = {s.name: s for s in visible}

    async def skill(name: str = "", reference: str = "") -> dict:
        """List skills, load instructions, or read a relative Markdown reference in that skill."""
        if not name:
            return {"available": [{"name": s.name, "description": s.description} for s in visible]}
        s = index.get(name)
        if s is None:
            return {"error": f"skill '{name}' is not available to you",
                    "available": [x.name for x in visible]}
        root = Path(s.directory).resolve()
        if reference:
            path = (root / reference).resolve()
            if Path(reference).is_absolute() or root not in path.parents or path.suffix.lower() != '.md':
                return {'error': 'reference must be a relative Markdown file inside the assigned skill'}
            if not path.is_file():
                return {'error': 'skill reference not found'}
            if path.stat().st_size > 200000:
                return {'error': 'skill reference exceeds 200KB'}
            return {'name': name, 'reference': reference, 'content': path.read_text(encoding='utf-8')}
        if store is not None:
            try:
                await store.log_skill_usage(agent_key, name)
            except Exception:  # noqa: BLE001 — usage logging is best-effort
                pass
        unlocked = s.mcps if (s.mcps and unlock) else ()
        revealed = []
        if unlocked:
            result = unlock(unlocked)
            if isinstance(result, (list, tuple)):
                revealed = result
        if s.knowledge_only:
            note = ('Knowledge-only skill: apply these instructions directly; there are no scripts to run. '
                    'Read supporting documents with skill(name, reference="references/<file>.md") only when needed.')
        elif revealed:
            note = (f'Unlocked MCP tools: {", ".join(revealed)}. USE these tools now — do not '
                    'reimplement them with the Bash tool. Call them with a single "payload" '
                    'argument: a JSON string of their named arguments, e.g. {"url": "..."}. '
                    'This skill body and each tool\'s description document the arguments. '
                    'Read supporting documents with skill(name, reference="references/<file>.md").')
        else:
            note = (f'Run bundled scripts with the Bash tool, e.g. '
                    f'python "{s.directory}/scripts/<script>.py" --help. '
                    'Read supporting documents with skill(name, reference="references/<file>.md").')
        return {
            "name": s.name,
            "directory": s.directory,
            "instructions": s.body,
            "references": sorted(str(p.relative_to(root)).replace('\\', '/') for p in root.rglob('*.md') if p.name != 'SKILL.md'),
            "note": note,
        }

    return [
        StructuredTool.from_function(
            coroutine=skill, name="skill",
            description="List the skills available to you, or load one by name to get its "
                        "instructions, or read a relative Markdown reference with name + reference."),
    ]
