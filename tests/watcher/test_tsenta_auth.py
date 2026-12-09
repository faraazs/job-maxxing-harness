import json
import logging
import os
import stat
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from tests.watcher.test_main_api import NOW, fresh_db
from watcher import tsenta_auth as ta
from watcher.tsenta import TsentaError

TOKENS = json.dumps({"access_token": "ACCESS-SECRET-1", "refresh_token": "REFRESH-SECRET-1", "client_id": "C1",
                     "expires_at": 0})


class Alerts(list):
    def __call__(self, title, body):
        self.append((title, body))


class FakeClient:
    def __init__(self, errors=()):
        self.errors, self.calls = list(errors), 0

    def _refresh(self):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ACCESS-SECRET-2"


GRANT = TsentaError(400, '{"error": "invalid_grant", "error_description": "refresh token expired REFRESH-SECRET-1"}')
DOWN = TsentaError(503, "upstream unavailable")


class BootstrapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "data" / "tsenta.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_bootstrap_writes_0600_with_source_hash(self):
        self.assertEqual(ta.bootstrap_tokens(self.path, TOKENS), "written")
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved["refresh_token"], "REFRESH-SECRET-1")
        self.assertIn("bootstrap_sha", saved)

    def test_bootstrap_keeps_file_for_same_value(self):
        ta.bootstrap_tokens(self.path, TOKENS)
        saved = json.loads(self.path.read_text())
        saved["access_token"] = "REFRESHED-SINCE"  # the service refreshed it; a restart must not undo that
        self.path.write_text(json.dumps(saved))
        self.assertEqual(ta.bootstrap_tokens(self.path, TOKENS), "kept")
        self.assertEqual(json.loads(self.path.read_text())["access_token"], "REFRESHED-SINCE")

    def test_bootstrap_replaces_file_after_new_sign_in(self):
        ta.bootstrap_tokens(self.path, TOKENS)
        new = json.dumps({**json.loads(TOKENS), "refresh_token": "REFRESH-SECRET-NEW"})
        self.assertEqual(ta.bootstrap_tokens(self.path, new), "written")
        self.assertEqual(json.loads(self.path.read_text())["refresh_token"], "REFRESH-SECRET-NEW")

    def test_bootstrap_without_env_is_none(self):
        self.assertEqual(ta.bootstrap_tokens(self.path, None), "none")
        self.assertEqual(ta.bootstrap_tokens(self.path, ""), "none")
        self.assertFalse(self.path.exists())

    def test_bad_json_is_refused_without_echoing_it(self):
        with self.assertLogs("watcher.tsenta_auth", level="WARNING") as logs:
            self.assertEqual(ta.bootstrap_tokens(self.path, "not json REFRESH-SECRET-1"), "none")
        self.assertNotIn("REFRESH-SECRET-1", "\n".join(logs.output))


class RefreshTest(unittest.TestCase):
    def setUp(self):
        _, self.c = fresh_db()

    def test_refresh_failure_pauses_and_alerts_once(self):
        alerts, client = Alerts(), FakeClient([GRANT, GRANT])
        self.assertFalse(ta.refresh(self.c, client, NOW, alerts))
        self.assertFalse(ta.refresh(self.c, client, NOW + timedelta(hours=1), alerts))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(ta.paused(self.c, NOW + timedelta(hours=1)), "signin")

    def test_refresh_success_clears_signin_pause(self):
        alerts = Alerts()
        ta.refresh(self.c, FakeClient([GRANT]), NOW, alerts)
        self.assertTrue(ta.refresh(self.c, FakeClient(), NOW + timedelta(hours=1), alerts))
        self.assertIsNone(ta.paused(self.c, NOW + timedelta(hours=1)))

    def test_refresh_server_error_retries_without_signin_alert(self):
        alerts, client = Alerts(), FakeClient([DOWN] * 7)
        for h in range(5):
            ta.refresh(self.c, client, NOW + timedelta(hours=h), alerts)
        self.assertEqual((alerts, ta.paused(self.c, NOW + timedelta(hours=5))), ([], None))
        ta.refresh(self.c, client, NOW + timedelta(hours=5), alerts)  # the 6th failure in a row
        ta.refresh(self.c, client, NOW + timedelta(hours=6), alerts)
        self.assertEqual(len(alerts), 1)
        self.assertIsNone(ta.paused(self.c, NOW + timedelta(hours=6)))

    def test_no_token_value_in_logs_or_alerts(self):
        alerts = Alerts()
        with self.assertLogs("watcher.tsenta_auth", level="INFO") as logs:
            ta.refresh(self.c, FakeClient([GRANT]), NOW, alerts)
            ta.refresh(self.c, FakeClient(), NOW, alerts)
        text = "\n".join(logs.output) + json.dumps(alerts)
        for secret in ("REFRESH-SECRET-1", "ACCESS-SECRET-2"):
            self.assertNotIn(secret, text)

    def test_pause_with_until_expires(self):
        ta.set_pause(self.c, "errors", NOW + timedelta(hours=4))
        self.assertEqual(ta.paused(self.c, NOW + timedelta(hours=3)), "errors")
        self.assertIsNone(ta.paused(self.c, NOW + timedelta(hours=4, minutes=1)))


if __name__ == "__main__":
    unittest.main()
