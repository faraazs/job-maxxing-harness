import base64
import io
import json
import logging
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from email import message_from_bytes
from pathlib import Path
from threading import Thread

from tests.cloud.test_followups_helper import Calls, run
from watcher import appmail, db, followups as fu
from watcher.api import make_server

ENV = {"GMAIL_CLIENT_ID": "cid", "GMAIL_CLIENT_SECRET": "csecret", "GMAIL_APP_REFRESH_TOKEN": "rtok-app"}
SECRET = "Call me at +1 555 010 0199"


def b64(s):
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def gm_msg(i, thread="thr0001", labels=("INBOX",)):
    return {"id": f"msg000{i}", "threadId": thread, "labelIds": list(labels), "snippet": "Hi there",
            "payload": {"mimeType": "multipart/alternative",
                        "headers": [{"name": "From", "value": "Sam <sam@example-co.test>"},
                                    {"name": "Subject", "value": "Next steps"},
                                    {"name": "Message-ID", "value": f"<id{i}@example-co.test>"}],
                        "parts": [{"mimeType": "text/html", "body": {"data": b64("<p>html</p>")}},
                                  {"mimeType": "text/plain", "body": {"data": b64(SECRET)}}]}}


class FakeGmail:
    """Gmail's REST API, enough for appmail. Records each call."""
    def __init__(self, fail=None):
        self.calls, self.fail, self.drafts, self.sent = [], fail, [], []

    def __call__(self, method, url, data=None, headers=None):
        self.calls.append((method, url, data, headers))
        if url == appmail.TOKEN_URL:
            return 200, json.dumps({"access_token": "acc", "expires_in": 3600}).encode()
        if self.fail:
            raise urllib.error.HTTPError(url, self.fail, "x", {}, io.BytesIO(b""))
        path = urllib.parse.urlparse(url).path.removeprefix("/gmail/v1/users/me")
        if path == "/threads":
            return 200, json.dumps({"threads": [{"id": "thr0001"}]}).encode()
        if path == "/threads/thr0001":
            return 200, json.dumps({"id": "thr0001", "messages": [gm_msg(1), gm_msg(2)]}).encode()
        if path == "/messages/msg0002":
            return 200, json.dumps(gm_msg(2)).encode()
        if path == "/drafts" and method == "GET":
            return 200, json.dumps({"drafts": [{"id": "d1", "message": {"threadId": "thr0001"}}]}).encode()
        if path == "/messages/send" and method == "POST":
            self.sent.append(json.loads(data))
            return 200, json.dumps({"id": "s1"}).encode()
        if path == "/drafts" and method == "POST":
            self.drafts.append(json.loads(data))
            return 200, json.dumps({"id": "d2"}).encode()
        raise AssertionError(f"unexpected {method} {path}")


class AppMailboxTest(unittest.TestCase):
    def setUp(self):
        self.g = FakeGmail()
        self.mb = appmail.AppMailbox(ENV, http=self.g)

    def test_configured_needs_all_three(self):
        self.assertTrue(appmail.configured(ENV))
        self.assertFalse(appmail.configured({**ENV, "GMAIL_APP_REFRESH_TOKEN": ""}))

    def test_threads_give_the_latest_message_and_thread_gives_plain_text(self):
        th = self.mb.threads()["threads"]
        self.assertEqual((th[0]["id"], th[0]["thread"], th[0]["messages"], th[0]["subject"]),
                         ("msg0002", "thr0001", 2, "Next steps"))
        self.assertNotIn("text", th[0])
        full = self.mb.thread("thr0001")
        self.assertEqual(full["messages"][1]["text"], SECRET)
        self.assertEqual(self.mb.drafts(), {"threads": ["thr0001"]})

    def test_a_draft_replies_in_thread_and_only_saves(self):
        res = self.mb.create_draft("msg0002", "sam@example-co.test", "Re: Next steps", "Thanks, Tuesday works.", cc=None)
        self.assertEqual(res, {"draft": "d2", "thread": "thr0001"})
        sent = self.g.drafts[0]["message"]
        self.assertEqual(sent["threadId"], "thr0001")
        m = message_from_bytes(base64.urlsafe_b64decode(sent["raw"]))
        self.assertEqual((m["To"], m["In-Reply-To"], m["Subject"]), ("sam@example-co.test", "<id2@example-co.test>",
                                                                     "Re: Next steps"))
        self.assertFalse([c for c in self.g.calls if "/send" in c[1]])

    def test_send_replies_in_thread(self):
        res = self.mb.send("msg0002", "sam@example-co.test", "Re: Next steps", "Thanks, Tuesday works.")
        self.assertEqual(res, {"sent": "s1", "thread": "thr0001"})
        sent = self.g.sent[0]
        m = message_from_bytes(base64.urlsafe_b64decode(sent["raw"]))
        self.assertEqual((sent["threadId"], m["In-Reply-To"]), ("thr0001", "<id2@example-co.test>"))

    def test_errors_and_logs_name_the_call_and_status_only(self):
        mb = appmail.AppMailbox(ENV, http=FakeGmail(fail=403))
        with self.assertLogs("watcher.appmail", level="WARNING") as logs:
            with self.assertRaises(appmail.AppMailError) as e:
                mb.threads()
        self.assertEqual(e.exception.status, 403)
        self.assertNotIn("rtok-app", " ".join(logs.output))
        self.assertIn("HTTP 403", logs.output[0])

    def test_validate_draft(self):
        ok = {"reply_to": "msg0002", "to": "a@b.test", "subject": "Re: x", "body": "Hi"}
        self.assertEqual(appmail.validate_draft(ok)[0]["cc"], None)
        self.assertIn("to is required", appmail.validate_draft({**ok, "to": ""})[1])
        self.assertIn("line breaks", appmail.validate_draft({**ok, "subject": "x\r\nBcc: z@z.test"})[1])


class AppMailApiTest(unittest.TestCase):
    FULL, BATCH = "full-token", "batch-token"

    def start(self, mailbox, mainmail=None, cap=15):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / "w.db"
        conn = db.connect(str(path))
        db.init_schema(conn)
        conn.close()
        self.srv = make_server(str(path), self.FULL, 0, batch_token=self.BATCH, appmail=mailbox,
                               mainmail=mainmail, reply_cap=cap)
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def call(self, method, path, token=None, body=None):
        req = urllib.request.Request(self.base + path, data=body, method=method)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    SEND = {"mailbox": "app", "thread": "thr0001", "reply_to": "msg0002", "to": "sam@example-co.test", "cc": None,
            "subject": "Re: Next steps", "body": "Thanks Sam, Tuesday, Dec 22, 10:00 to 10:45am CT works for me."}

    def test_send_route_checks_the_reply_counts_and_caps(self):
        g = FakeGmail()
        main = type("Main", (), {"replies": [], "reply": lambda self, *a, **k: self.replies.append((a, k)) or True})()
        self.start(appmail.AppMailbox(ENV, http=g), mainmail=main, cap=2)
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)
        put = lambda d: self.call("PUT", "/v1/mail/send", self.BATCH, json.dumps(d).encode())  # noqa: E731
        self.assertEqual(self.call("PUT", "/v1/mail/send", None, json.dumps(self.SEND).encode())[0], 401)
        for bad, why in ((dict(self.SEND, body="Sure, my SSN ends in 1234."), "identity"),
                         (dict(self.SEND, body="Here is a copy of my passport."), "identity"),
                         (dict(self.SEND, body="Driver's license attached."), "identity"),
                         (dict(self.SEND, body="Call me at 555 010 0199."), "long number"),
                         (dict(self.SEND, body="I'm looking for $150k."), "pay figure"),
                         (dict(self.SEND, to="recruiter@gmail.com"), "free-mail"),
                         (dict(self.SEND, to="a@x.test, b@x.test"), "one to address")):
            code, body = put(bad)
            self.assertEqual(code, 400, bad["body"])
            self.assertIn(why, body)
        self.assertFalse(g.sent)
        code, body = put(self.SEND)
        self.assertEqual((code, json.loads(body)["sent"]), (200, "s1"))
        self.assertEqual(put(self.SEND)[0], 409)  # the same thread twice in 12 hours
        self.assertEqual(put(dict(self.SEND, mailbox="main", thread="thr0002"))[0], 200)
        self.assertEqual(len(main.replies), 1)
        self.assertEqual(put(dict(self.SEND, thread="thr0003"))[0], 429)  # cap of 2 used
        self.assertEqual(len(g.sent), 1)

    def test_routes_take_the_batch_token(self):
        g = FakeGmail()
        self.start(appmail.AppMailbox(ENV, http=g))
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.assertEqual(self.call("GET", "/v1/appmail/threads")[0], 401)
        code, body = self.call("GET", "/v1/appmail/threads", self.BATCH)
        self.assertEqual((code, json.loads(body)["threads"][0]["id"]), (200, "msg0002"))
        self.assertEqual(json.loads(self.call("GET", "/v1/appmail/threads/thr0001", self.BATCH)[1])["messages"][1]["text"],
                         SECRET)
        self.assertEqual(json.loads(self.call("GET", "/v1/appmail/drafts", self.BATCH)[1]), {"threads": ["thr0001"]})
        d = {"reply_to": "msg0002", "to": "sam@example-co.test", "cc": None, "subject": "Re: Next steps", "body": "Thanks"}
        code, body = self.call("PUT", "/v1/appmail/drafts", self.BATCH, json.dumps(d).encode())
        self.assertEqual((code, json.loads(body)["draft"]), (200, "d2"))
        self.assertEqual(self.call("PUT", "/v1/appmail/drafts", self.BATCH, b'{"to": ""}')[0], 400)
        self.assertEqual(self.call("PUT", "/v1/appmail/send", self.BATCH, b"{}")[0], 404)  # sends go to /v1/mail/send
        self.assertEqual(self.call("GET", "/v1/status", self.BATCH)[0], 401)
        self.assertFalse([c for c in g.calls if "/send" in c[1]])

    def test_routes_say_503_when_not_set_up(self):
        self.start(None)
        self.assertEqual(self.call("GET", "/v1/appmail/threads", self.BATCH)[0], 503)


class HelperAppTest(unittest.TestCase):
    def test_app_commands_call_the_watcher(self):
        calls = Calls(result={"threads": []})
        self.assertEqual(run(["app-threads"], calls)[0], 0)
        self.assertEqual(run(["app-thread", "thr0001"], calls)[0], 0)
        self.assertEqual(run(["app-drafts"], calls)[0], 0)
        d = json.dumps({"reply_to": "msg0002", "to": "a@b.test", "subject": "Re: x", "body": "Hi"})
        self.assertEqual(run(["app-draft"], calls, d)[0], 0)
        self.assertEqual([c[:2] for c in calls], [("GET", "/v1/appmail/threads"), ("GET", "/v1/appmail/threads/thr0001"),
                                                  ("GET", "/v1/appmail/drafts"), ("PUT", "/v1/appmail/drafts")])

    def test_not_set_up_exits_3_and_bad_input_exits_2(self):
        err = urllib.error.HTTPError("u", 503, "x", {}, io.BytesIO(b""))
        self.assertEqual(run(["app-threads"], Calls(error=err))[0], 3)
        self.assertEqual(run(["app-thread", "../status"], Calls())[0], 2)
        self.assertEqual(run(["app-draft"], Calls(), '{"to": "x"}')[0], 2)


class FollowupMailboxTest(unittest.TestCase):
    def test_app_mailbox_items_push_with_the_mailbox_named(self):
        from tests.watcher.test_main_api import NOW, fresh_db
        _, c = fresh_db()
        items, why = fu.validate({"items": [{"thread": "thr0001", "message": "msg0002", "kind": "question",
                                             "company": "Acme", "mailbox": "app"}]})
        self.assertIsNone(why)
        pushes = []
        fu.record(c, NOW, items, lambda t, b, p: pushes.append((t, b)) or True)
        self.assertEqual(pushes, [("Draft ready: Acme", "Reply to a recruiter drafted in the application Gmail")])
        sent, why = fu.validate({"items": [{"thread": "thr0002", "message": "msg0003", "kind": "interview",
                                            "company": "Acme", "mailbox": "app", "sent": True, "booked": "2026-12-22T10:00"},
                                           {"thread": "thr0003", "message": "msg0004", "kind": "vendor", "company": "Body Shop"}]})
        self.assertIsNone(why)
        pushes.clear()
        fu.record(c, NOW, sent, lambda t, b, p: pushes.append((t, b)) or True)
        self.assertEqual(pushes, [("Replied: Acme", "Interview reply sent; on your calendar Tue Dec 22, 10:00 AM "
                                                    "(application Gmail)")])
        self.assertIn("sent must be", fu.validate({"items": [{"thread": "thr0001", "message": "msg0002", "kind": "needs_input",
                                                               "company": "A", "sent": True}]})[1])
        self.assertIn("booked must be", fu.validate({"items": [{"thread": "thr0001", "message": "msg0002", "kind": "interview",
                                                                 "company": "A", "booked": "Tuesday 10am"}]})[1])
        self.assertIn("mailbox must be main or app", fu.validate({"items": [{"thread": "thr0001", "message": "msg0002",
                                                                             "kind": "skip", "mailbox": "x"}]})[1])


if __name__ == "__main__":
    unittest.main()
