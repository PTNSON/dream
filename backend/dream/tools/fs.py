"""Filesystem tools.

read_file / write_file / edit_file / list_dir (+ glob_search / grep_search for the planner).
All paths are CONFINED to the agent's working directory (relative paths resolve there; a path
that escapes it is refused).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from langchain_core.tools import StructuredTool

_MAX_READ = 200_000       # bytes returned by read_file
_MAX_GREP_HITS = 200


def _base(base_dir: str) -> Path:
    p = Path(base_dir).resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


def _safe(base: Path, rel: str) -> Path:
    target = (base / rel).resolve()
    if base != target and base not in target.parents:
        raise ValueError(f"path '{rel}' escapes the working directory")
    return target


def make_fs_tools(base_dir: str, full: bool) -> list:
    """full=True adds glob/grep (planner); workers get the read/write/edit/ls subset."""
    base = _base(base_dir)

    async def read_file(path: str) -> str:
        p = _safe(base, path)
        data = p.read_bytes()[:_MAX_READ]
        return data.decode("utf-8", errors="replace")

    async def write_file(path: str, content: str) -> str:
        p = _safe(base, path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"wrote {len(content)} chars to {path}"

    async def edit_file(path: str, old: str, new: str) -> str:
        p = _safe(base, path)
        text = p.read_text(encoding="utf-8")
        if old not in text:
            return "old string not found"
        if text.count(old) > 1:
            return "old string is not unique; add more context"
        p.write_text(text.replace(old, new, 1), encoding="utf-8")
        return f"edited {path}"

    async def list_dir(path: str = ".") -> list:
        p = _safe(base, path)
        if not p.exists():
            return []
        return sorted(e.name + ("/" if e.is_dir() else "") for e in p.iterdir())

    tools = [
        StructuredTool.from_function(coroutine=read_file, name="read_file",
            description="Read a UTF-8 file from the working directory."),
        StructuredTool.from_function(coroutine=write_file, name="write_file",
            description="Write (overwrite) a file in the working directory."),
        StructuredTool.from_function(coroutine=edit_file, name="edit_file",
            description="Replace a unique old string with a new string in a file."),
        StructuredTool.from_function(coroutine=list_dir, name="list_dir",
            description="List entries of a directory in the working directory."),
    ]

    if not full:
        return tools

    async def glob_search(pattern: str) -> list:
        return sorted(str(p.relative_to(base)) for p in base.glob(pattern) if p.is_file())

    async def grep_search(pattern: str, path: str = ".") -> list:
        rx = re.compile(pattern)
        root = _safe(base, path)
        hits: list[str] = []
        files = [root] if root.is_file() else [f for f in root.rglob("*") if f.is_file()]
        for f in files:
            try:
                for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{f.relative_to(base)}:{i}: {line[:200]}")
                        if len(hits) >= _MAX_GREP_HITS:
                            return hits
            except Exception:  # noqa: BLE001 — skip unreadable files
                continue
        return hits

    tools += [
        StructuredTool.from_function(coroutine=glob_search, name="glob_search",
            description="Find files matching a glob pattern under the working directory."),
        StructuredTool.from_function(coroutine=grep_search, name="grep_search",
            description="Regex-search file contents under the working directory."),
    ]
    return tools
