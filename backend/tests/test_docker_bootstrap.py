"""Container startup credentials: persistence, sharing and explicit overrides."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from docker_bootstrap import bootstrap
from docker_entrypoint import load_token


class DockerBootstrapTests(unittest.TestCase):
    def test_first_start_and_restart_share_the_same_token(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config" / "api-token"
            bootstrap(path)
            first = path.read_text().strip()
            self.assertGreaterEqual(len(first), 48)
            bootstrap(path)
            self.assertEqual(path.read_text().strip(), first)
            with patch.dict(os.environ, {"DREAM_API_TOKEN": "", "DREAM_API_TOKEN_FILE": str(path)}):
                load_token()
                self.assertEqual(os.environ["DREAM_API_TOKEN"], first)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)

    def test_concurrent_initialization_never_publishes_a_partial_token(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "api-token"
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(lambda _: bootstrap(path), range(16)))
            self.assertGreaterEqual(len(path.read_text().strip()), 48)
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_explicit_token_does_not_require_a_shared_file(self):
        with patch.dict(os.environ, {"DREAM_API_TOKEN": "explicit-token", "DREAM_API_TOKEN_FILE": "missing-file"}):
            load_token()
            self.assertEqual(os.environ["DREAM_API_TOKEN"], "explicit-token")

    def test_corrupt_volume_fails_instead_of_disabling_authentication(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "api-token"
            path.write_text("\n")
            with self.assertRaisesRegex(RuntimeError, "empty"):
                bootstrap(path)
            with patch.dict(os.environ, {"DREAM_API_TOKEN": "", "DREAM_API_TOKEN_FILE": str(path)}):
                with self.assertRaisesRegex(RuntimeError, "empty"):
                    load_token()

    def test_cli_without_token_file_keeps_its_existing_behavior(self):
        with patch.dict(os.environ, {}, clear=True):
            load_token()
            self.assertNotIn("DREAM_API_TOKEN", os.environ)


if __name__ == "__main__":
    unittest.main()
