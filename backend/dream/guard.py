"""Guard — the tool-approval gate for command execution.

Every shell command passes authorize() FIRST. Layers, in order:
  1. a hard denylist of catastrophic host-damage patterns (always blocked);
  2. the configured mode: "deny" (nothing runs), "approve" (an operator OKs each command,
     serialized through a lock), or "allow" (runs after the denylist — isolated labs only).

This is a safety gate, not a sandbox. Real isolation = run the whole system in a container
or throwaway VM, against only authorized targets. The guard just prevents the obviously
destructive and keeps a human in the loop by default.
"""
from __future__ import annotations

import asyncio
import re
from typing import Awaitable, Callable, Optional

from .config import CONFIG

# Catastrophic patterns refused regardless of mode.
_DENY_PATTERNS = [
    r"\brm\s+-rf\s+(/|~|\*)",             # wipe root / home / cwd
    r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;",  # fork bomb
    r"\bmkfs\.",                           # format filesystem
    r"\bdd\b.*\bof=/dev/",                 # overwrite block device
    r">\s*/dev/sd[a-z]",                   # ditto
    r"\b(shutdown|reboot|halt|poweroff|init\s+0)\b",
    r"\bchmod\s+-R\s+0*777\s+/\b",
    r">\s*/etc/(passwd|shadow|sudoers)",
]
_DENY_RE = [re.compile(p) for p in _DENY_PATTERNS]

Approver = Callable[[str], Awaitable[bool]]


class Guard:
    def __init__(self) -> None:
        self._approver: Optional[Approver] = None
        self._lock = asyncio.Lock()  # serialize concurrent approval prompts

    def set_approver(self, fn: Optional[Approver]) -> None:
        self._approver = fn

    async def authorize(self, command: str) -> tuple[bool, str]:
        for rx in _DENY_RE:
            if rx.search(command):
                return False, f"blocked by denylist ({rx.pattern})"
        mode = CONFIG.command_mode
        if mode == "allow":
            return True, "allow mode"
        if mode == "deny":
            return False, "command execution disabled (DREAM_CMD_MODE=deny)"
        # approve mode
        if self._approver is None:
            return False, "no approver configured; auto-denied (set one or use allow mode)"
        async with self._lock:
            ok = await self._approver(command)
        return (ok, "approved by operator") if ok else (False, "denied by operator")


_guard = Guard()


def get_guard() -> Guard:
    return _guard
