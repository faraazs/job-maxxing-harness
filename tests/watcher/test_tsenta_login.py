import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tests.watcher.fakeserver import FakeServer, js
from watcher.tsenta import TokenStore

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "watcher"))
import tsenta_login  # noqa: E402


class LoginTest(unittest.TestCase):
    def test_start_verify_save(self):
        def start(h, body):
            d = json.loads(body)
            assert d["email"] == "me@example.com" and d["agent_name"] == "Job watcher"
            return js(200, {"signup_id": "as_1", "sent_to": "m***@example.com", "expires_in": 600, "next": "verify"})

        def verify(h, body):
            d = json.loads(body)
            assert d == {"signup_id": "as_1", "code": "123456"}
            return js(200, {"account": "existing", "access_token": "SECRET-A", "token_type": "Bearer", "expires_in": 3600,
                            "refresh_token": "SECRET-R", "client_id": "C9"})

        store = TokenStore(Path(tempfile.mkdtemp()) / "t.json")
        out = io.StringIO()
        with FakeServer({("POST", "/api/v1/agent-signup/start"): start,
                         ("POST", "/api/v1/agent-signup/verify"): verify}) as srv, redirect_stdout(out):
            account = tsenta_login.login("me@example.com", lambda prompt: "123456", store, base_url=srv.url)
        saved = store.load()
        self.assertEqual(account, "existing")
        self.assertEqual((saved["access_token"], saved["refresh_token"], saved["client_id"]), ("SECRET-A", "SECRET-R", "C9"))
        self.assertGreater(saved["expires_at"], 0)
        self.assertNotIn("SECRET", out.getvalue())


if __name__ == "__main__":
    unittest.main()
