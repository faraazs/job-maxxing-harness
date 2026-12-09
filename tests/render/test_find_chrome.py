import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "render"))
import build  # noqa: E402

MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class FindChromeTest(unittest.TestCase):
    def test_env_var_wins(self):
        with tempfile.NamedTemporaryFile() as f, mock.patch.dict(os.environ, {"CHROME_BIN": f.name}):
            self.assertEqual(build.find_chrome(), f.name)

    def test_chrome_path_used_when_chrome_bin_unset(self):
        # Claude's cloud image ships Chrome for Testing and points CHROME_PATH at it.
        env = {k: v for k, v in os.environ.items() if k not in ("CHROME_BIN", "CHROME_PATH")}
        with tempfile.NamedTemporaryFile() as f:
            env["CHROME_PATH"] = f.name
            with mock.patch.dict(os.environ, env, clear=True), \
                 mock.patch("shutil.which", return_value="/usr/bin/chromium-browser"):
                self.assertEqual(build.find_chrome(), f.name)

    def test_mac_path_when_present(self):
        env = {k: v for k, v in os.environ.items() if k not in ("CHROME_BIN", "CHROME_PATH")}
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(Path, "exists", lambda self: str(self) == MAC), \
             mock.patch("shutil.which", return_value=None):
            self.assertEqual(build.find_chrome(), MAC)

    def test_which_fallback_order(self):
        env = {k: v for k, v in os.environ.items() if k not in ("CHROME_BIN", "CHROME_PATH")}
        asked = []

        def which(name):
            asked.append(name)
            return "/usr/bin/google-chrome" if name == "google-chrome" else None

        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(Path, "exists", lambda self: False), \
             mock.patch("shutil.which", side_effect=which):
            self.assertEqual(build.find_chrome(), "/usr/bin/google-chrome")
        self.assertEqual(asked, ["chromium", "chromium-browser", "google-chrome"])

    def test_none_found_exits(self):
        env = {k: v for k, v in os.environ.items() if k not in ("CHROME_BIN", "CHROME_PATH")}
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(Path, "exists", lambda self: False), \
             mock.patch("shutil.which", return_value=None):
            with self.assertRaises(SystemExit):
                build.find_chrome()

    def test_root_adds_no_sandbox(self):
        with mock.patch("os.geteuid", return_value=0):
            self.assertIn("--no-sandbox", build.chrome_flags())
        with mock.patch("os.geteuid", return_value=501):
            self.assertNotIn("--no-sandbox", build.chrome_flags())


if __name__ == "__main__":
    unittest.main()
