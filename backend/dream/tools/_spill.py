"""Large tool-output spill — cmd-output head+pointer behavior.

Instead of truncating (losing data), write the full output to a file in the working dir
and hand the model a head slice plus a pointer it can read_file() for the rest.
"""
from __future__ import annotations

import os
import uuid

_HEAD = 30000  # chars shown inline before spilling (Weaver SDK default)


def spill(text: str, workdir: str, label: str) -> str:
    if len(text) <= _HEAD:
        return text
    out_dir = os.path.join(workdir, "cmd-output")
    os.makedirs(out_dir, exist_ok=True)
    name = f"{label}-{uuid.uuid4().hex[:8]}.txt"
    with open(os.path.join(out_dir, name), "w", encoding="utf-8") as fh:
        fh.write(text)
    rel = f"cmd-output/{name}"
    return (text[:_HEAD]
            + f"\n…[truncated; full {len(text)} chars saved to {rel}; "
              f"use Read('{rel}') to read more]")
