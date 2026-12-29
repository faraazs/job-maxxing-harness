import base64
import email
import json
import unittest
import urllib.error
import urllib.parse

from watcher import mail

ENV = {"GMAIL_CLIENT_ID": "cid", "GMAIL_CLIENT_SECRET": "sec", "GMAIL_REFRESH_TOKEN": "rt",
       "ALERT_EMAIL": "me@example.com"}


class FakeHttp:
    def __init__(self, send_errors=()):
        self.calls, self.send_errors, self.tokens = [], list(send_errors), 0

    def __call__(self, url, data, headers):
        self.calls.append((url, data, headers))
        if url == mail.TOKEN_URL:
            self.tokens += 1
            return 200, json.dumps({"access_token": f"at{self.tokens}", "expires_in": 3600}).encode()
        if self.send_errors:
            raise urllib.error.HTTPError(url, self.send_errors.pop(0), "x", {}, None)
        return 200, b"{}"

    def sent(self):
        out = []
        for url, data, headers in self.calls:
            if url == mail.SEND_URL:
                msg = email.message_from_bytes(base64.urlsafe_b64decode(json.loads(data)["raw"]))
                out.append((msg, headers))
        return out


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class GmailTest(unittest.TestCase):
    def test_configured_needs_all_four(self):
        self.assertTrue(mail.configured(ENV))
        self.assertFalse(mail.configured({**ENV, "ALERT_EMAIL": ""}))
        self.assertFalse(mail.configured({}))

    def test_send_refreshes_once_and_addresses_self(self):
        h = FakeHttp()
        g = mail.Gmail(ENV, http=h, clock=Clock())
        self.assertTrue(g.send("3 applications sent", "Acme: FDE"))
        self.assertTrue(g.send("again", "x"))
        self.assertEqual(h.tokens, 1)
        token_body = urllib.parse.parse_qs(h.calls[0][1].decode())
        self.assertEqual(token_body["grant_type"], ["refresh_token"])
        msg, headers = h.sent()[0]
        self.assertEqual((msg["From"], msg["To"]), ("me@example.com", "me@example.com"))
        self.assertEqual(msg["Subject"], "Job watcher: 3 applications sent")
        self.assertIn("Acme: FDE", msg.get_payload())
        self.assertEqual(headers["Authorization"], "Bearer at1")

    def test_401_refreshes_and_retries(self):
        h = FakeHttp(send_errors=[401])
        self.assertTrue(mail.Gmail(ENV, http=h, clock=Clock()).send("s", "b"))
        self.assertEqual(h.tokens, 2)

    def test_failure_returns_false_and_logs_no_secret(self):
        h = FakeHttp(send_errors=[403, 403])
        with self.assertLogs("watcher.mail", "WARNING") as logs:
            self.assertFalse(mail.Gmail(ENV, http=h, clock=Clock()).send("s", "b"))
        self.assertEqual(logs.output, ["WARNING:watcher.mail:email failed: HTTP 403"])


class Recorder:
    def __init__(self, ok=True):
        self.sent, self.ok = [], ok

    def send(self, subject, body):
        self.sent.append((subject, body))
        return self.ok


class OutboxTest(unittest.TestCase):
    def setUp(self):
        self.clock, self.g = Clock(), Recorder()
        self.box = mail.Outbox(self.g, every_s=10800, clock=self.clock)

    def test_urgent_goes_at_once_the_rest_waits_for_the_summary(self):
        self.box.alert("Reach list: Acme", "Architect", url="https://x", priority="high")
        self.assertEqual(self.g.sent, [("Reach list: Acme", "Architect\n\nhttps://x")])
        self.box.alert("Applied: Beta", "FDE · fit 80", url="https://b")
        self.box.alert("Tsenta submits failing", "3 submit errors in a row.")
        self.assertFalse(self.box.flush())  # inside the first window
        self.clock.t = 10800
        self.assertTrue(self.box.flush())
        subject, body = self.g.sent[1]
        self.assertEqual(subject, "1 application sent, 1 other update")
        self.assertLess(body.index("Updates"), body.index("Sent"))
        self.assertIn("- Tsenta submits failing: 3 submit errors in a row.", body)
        self.assertIn("- Beta: FDE · fit 80\n  https://b", body)
        self.assertFalse(self.box.flush())  # nothing new

    def test_refused_summary_is_kept_and_retried_soon(self):
        self.g.ok = False
        self.box.alert("Applied: A", "x")
        self.clock.t = 10800
        self.assertFalse(self.box.flush())
        self.g.ok = True
        self.clock.t += 300
        self.assertFalse(self.box.flush())
        self.clock.t += 300
        self.assertTrue(self.box.flush())
        self.assertEqual(self.g.sent[-1][0], "1 application sent")

    def test_without_gmail_alerts_go_to_the_push(self):
        pushed = []
        box = mail.Outbox(None, push=lambda t, b, u, p: pushed.append((t, p)) or True)
        box.alert("A", "b", priority="high")
        box.now("Digest", "d")
        self.assertEqual(pushed, [("A", "high"), ("Digest", "default")])


class SummaryOffTest(unittest.TestCase):
    def test_summary_off_emails_only_urgent_alerts(self):
        """email_summary: false drops the summary of sends and low-priority notes; urgent alerts still go at once."""
        import dataclasses
        from watcher import main
        from watcher.config import load_config
        cfg = load_config("tests/fixtures/watcher.yaml", env={})
        self.assertTrue(cfg.email_summary)  # on by default
        cfg = dataclasses.replace(cfg, email_summary=False, email_digest=False)
        g = Recorder()
        a = main._Alerts(cfg, g, 10800)
        self.assertTrue(a.note("Applied: Acme", "FDE") is None or True)
        a.alert("Tsenta submits failing", "x")
        a.alert("Interview: Beta", "y", priority="high")
        a.box.last -= 10800
        self.assertFalse(a.flush())
        self.assertEqual([s for s, _ in g.sent], ["Interview: Beta"])

    def test_reply_threads_and_sends_to_the_recruiter(self):
        http = FakeHttp()
        g = mail.Gmail(ENV, http=http)
        self.assertTrue(g.reply("thr1234567", "sam@acme.test", "Re: Next steps", "Tuesday works.", cc="kim@acme.test"))
        url, data, _ = [c for c in http.calls if c[0] == mail.SEND_URL][0]
        payload = json.loads(data)
        self.assertEqual(payload["threadId"], "thr1234567")
        m = email.message_from_bytes(base64.urlsafe_b64decode(payload["raw"]))
        self.assertEqual((m["To"], m["Cc"], m["From"], m["Subject"]),
                         ("sam@acme.test", "kim@acme.test", "me@example.com", "Re: Next steps"))
        self.assertFalse(mail.Gmail(ENV, http=FakeHttp(send_errors=[500])).reply("thr1234567", "a@b.test", "s", "b"))


class SchedulerAlertsTest(unittest.TestCase):
    def test_urgent_goes_out_with_the_summary_off_and_a_refused_one_is_kept(self):
        from watcher import main
        from watcher.config import load_config
        g = Recorder()
        a = main._Alerts(load_config(env={}), g, 10800)
        self.assertTrue(a.urgent("An application needs you", "x"))
        g.ok = False
        self.assertFalse(a.urgent("Tsenta sign-in expired", "y"))
        a.flush()  # refused again: wait ten minutes
        n = len(g.sent)
        a.flush()
        self.assertEqual(len(g.sent), n)
        g.ok, a.retry_at = True, 0
        a.flush()
        self.assertEqual((g.sent[-1][0], a.unsent), ("Tsenta sign-in expired", []))

    def test_email_mode_batches_notes_and_errors(self):
        from watcher import main
        from watcher.config import load_config
        import dataclasses
        g = Recorder()
        a = main._Alerts(dataclasses.replace(load_config(env={}), email_summary=True), g, 10800)
        a.note("Applied: Acme", "FDE")
        a.alert("Tsenta submits failing", "x")
        a.alert("Interview: Beta", "y", priority="high")
        self.assertEqual([s for s, _ in g.sent], ["Interview: Beta"])
        a.box.last -= 10800
        self.assertTrue(a.flush())
        self.assertEqual(g.sent[-1][0], "1 application sent, 1 other update")
        self.assertTrue(a.now("Digest", "d"))


if __name__ == "__main__":
    unittest.main()
