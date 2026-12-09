import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tailor"))
import pull  # noqa: E402


class TokenTest(unittest.TestCase):
    def _token_from(self, line):
        with tempfile.TemporaryDirectory() as home:
            env = Path(home) / ".config" / "job-watcher" / "watcher.env"
            env.parent.mkdir(parents=True)
            env.write_text(f"NTFY_TOPIC=topic\n{line}\nBATCH_API_TOKEN=other\n")
            with mock.patch.dict(os.environ, {"HOME": home}):
                return pull._token()

    def test_double_quoted_token_loses_its_quotes(self):
        self.assertEqual(self._token_from('WATCHER_API_TOKEN="abc123"'), "abc123")

    def test_single_quoted_token_loses_its_quotes(self):
        self.assertEqual(self._token_from("WATCHER_API_TOKEN='abc123'"), "abc123")

    def test_bare_token_is_unchanged(self):
        self.assertEqual(self._token_from("WATCHER_API_TOKEN=abc123"), "abc123")


if __name__ == "__main__":
    unittest.main()
