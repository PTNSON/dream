"""Create the shared, persistent API credential before either server starts."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import tempfile


def bootstrap(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # The web image runs as node (UID/GID 1000); its volume is read-only.
    path.parent.chmod(0o750)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        os.chown(path.parent, 0, 1000)
    if not path.exists():
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".api-token-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(secrets.token_urlsafe(48) + "\n")
            os.chmod(temporary, 0o640)
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                os.chown(temporary, 0, 1000)
            try:
                # Publish only a complete credential, without rotating an existing one.
                os.link(temporary, path)
            except FileExistsError:
                pass
        finally:
            os.unlink(temporary)
    if not path.read_text(encoding="utf-8").strip():
        raise RuntimeError("The shared API token file is empty.")
    path.chmod(0o640)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        os.chown(path, 0, 1000)


if __name__ == "__main__":
    bootstrap(Path(os.environ.get("DREAM_API_TOKEN_FILE", "/run/dream/api-token")))
    print("Dream internal authentication is ready.")
