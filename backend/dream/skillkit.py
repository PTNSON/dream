"""Skill registry — load on-disk skills (SKILL.md + scripts) from a directory.

A skill is a folder under the skills dir containing SKILL.md with YAML-ish frontmatter:

    ---
    name: api-recon
    description: Use to inventory a website's API interfaces within authorized scope.
    ---
    <markdown instructions, referencing scripts/ by relative path>

The registry parses the frontmatter + body; the "skill" meta-tool (tools/skill.py) lists
visible skills and, on load, hands the agent the instructions + the skill's absolute path so
it can run the bundled scripts via run_command.
"""
from __future__ import annotations

import pathlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    directory: str   # absolute path to the skill folder
    body: str        # SKILL.md content below the frontmatter


def _parse_skill_md(path: pathlib.Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    meta: dict = {}
    body = text
    if text.lstrip().startswith("---"):
        rest = text.lstrip()[3:]
        end = rest.find("\n---")
        if end != -1:
            front = rest[:end]
            body = rest[end + 4:].lstrip("\n")
            for line in front.splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    meta[k.strip()] = v.strip()
    return meta, body


def load_dir(skills_dir: str) -> list[Skill]:
    root = pathlib.Path(skills_dir)
    out: list[Skill] = []
    if not root.is_dir():
        return out
    for sub in sorted(p for p in root.iterdir() if p.is_dir()):
        md = sub / "SKILL.md"
        if not md.is_file():
            continue
        meta, body = _parse_skill_md(md)
        name = meta.get("name") or sub.name
        out.append(Skill(name=name, description=meta.get("description", ""),
                         directory=str(sub.resolve()), body=body))
    return out


_cache: dict[str, list[Skill]] = {}


def get_registry(skills_dir: str) -> list[Skill]:
    if skills_dir not in _cache:
        _cache[skills_dir] = load_dir(skills_dir)
    return _cache[skills_dir]


# Initial defaults only (mirrors ScopeWeaver's builtinSkillVisibility).
# Registry assignments take effect at invocation time; seeding preserves edits.
DEFAULT_SKILL_VISIBILITY: dict[str, list[str]] = {
    "worker": ["api-recon"],
}


def visible_for(agent_key: str) -> list[str]:
    return DEFAULT_SKILL_VISIBILITY.get(agent_key, [])
