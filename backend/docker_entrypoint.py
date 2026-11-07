"""Load container-only credentials before importing the API or agent config."""
from __future__ import annotations

import os
from pathlib import Path
import sys


def load_token() -> None:
    if os.environ.get("DREAM_API_TOKEN", "").strip():
        return
    source = os.environ.get("DREAM_API_TOKEN_FILE")
    if source:
        token = Path(source).read_text(encoding="utf-8").strip()
        if not token:
            raise RuntimeError("The shared API token file is empty.")
        os.environ["DREAM_API_TOKEN"] = token


if __name__ == "__main__":
    load_token()
    os.execvp(sys.argv[1], sys.argv[1:])
