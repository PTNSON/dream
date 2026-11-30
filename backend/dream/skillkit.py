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
import re
from dataclasses import dataclass

import yaml


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    directory: str   # absolute path to the skill folder
    body: str        # SKILL.md content below the frontmatter
    license: str = ""
    compatibility: str = ""
    mcps: tuple[str, ...] = ()
    kind: str = ""   # "knowledge" = instructions/references only, no scripts or probing

    @property
    def knowledge_only(self) -> bool:
        return self.kind == "knowledge" and not self.mcps


def parse_skill_markdown(text: str) -> tuple[dict, str]:
    front = re.match(r"\A\s*---[ \t]*\r?\n([\s\S]*?)^---[ \t]*(?:\r?\n|$)",
                     text, re.MULTILINE)
    if not front:
        return {}, text
    try:
        meta = yaml.safe_load(front[1])
    except yaml.YAMLError:
        # Older DREAM packages wrote plain metadata values without YAML quoting.
        meta = {}
        for line in front[1].splitlines():
            key, separator, value = line.partition(":")
            if separator:
                meta[key.strip()] = value.strip()
    return (meta if isinstance(meta, dict) else {}), text[front.end():]


def skill_markdown(meta: dict, body: str) -> str:
    front = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
    return f"---\n{front}---\n{body}"


def load_dir(skills_dir: str) -> list[Skill]:
    root = pathlib.Path(skills_dir)
    out: list[Skill] = []
    if not root.is_dir():
        return out
    for sub in sorted(p for p in root.iterdir()
                      if not p.name.startswith(".") and not p.is_symlink() and p.is_dir()):
        md = sub / "SKILL.md"
        if md.is_symlink() or not md.is_file():
            continue
        try:
            meta, body = parse_skill_markdown(md.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            continue
        name = meta.get("name")
        mcps = meta.get("mcps")
        out.append(Skill(
            name=name if isinstance(name, str) and name else sub.name,
            description=str(meta.get("description") or ""),
            directory=str(sub.resolve()), body=body.lstrip("\n"),
            license=str(meta.get("license") or ""),
            compatibility=str(meta.get("compatibility") or ""),
            mcps=tuple(m for m in mcps if isinstance(m, str)) if isinstance(mcps, list) else (),
            kind=str(meta.get("kind") or ""),
        ))
    return out


_cache: dict[str, list[Skill]] = {}


def get_registry(skills_dir: str) -> list[Skill]:
    if skills_dir not in _cache:
        _cache[skills_dir] = load_dir(skills_dir)
    return _cache[skills_dir]


# Initial defaults only (mirrors ScopeWeaver's builtinSkillVisibility).
# Registry assignments take effect at invocation time; seeding preserves edits.
DEFAULT_SKILL_VISIBILITY: dict[str, list[str]] = {
    "worker": ["api-recon", "web-recon", "web-discovery", "web-scan", "web-exploit"],
    "reporter": ["owasp-top10-2025"],
}

# Roles without shell/probe tools may only receive knowledge-only skills.
KNOWLEDGE_ONLY_ROLES = ("reporter",)


def visible_for(agent_key: str) -> list[str]:
    return DEFAULT_SKILL_VISIBILITY.get(agent_key, [])
