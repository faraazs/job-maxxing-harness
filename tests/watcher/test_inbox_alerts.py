import json
import logging
import unittest
from datetime import timedelta

from tests.watcher.test_main_api import NOW, fresh_db
from watcher import db, inbox_alerts as ia
from watcher.tsenta import TsentaError

# Invented mail. The subject, snippet, sender name and addresses must never reach a push or a log line.
SECRET_BITS = ("Pat Example and Sam Sample", "+1 555 010 0199", "sam@example-co.test", "me@example.test", "Sam Sample")


def msg(i, category, at, needs_reply=False, company=None, role=None, sender="sam@example-co.test", direction="INBOUND"):
    app = {"id": f"a{i}", "companyName": company, "trackedApplication": {"positionTitle": role}} if company else None
    return {"id": f"m{i}", "from": sender, "fromName": "Sam Sample", "to": "Pat Example <me@example.test>",
            "subject": "Pat Example and Sam Sample", "snippet": "Call me at +1 555 010 0199", "category": category,
            "receivedAt": db.iso(at), "needsReply": needs_reply, "direction": direction, "application": app,
            "applicationId": app and app["id"]}


class Client:
    """Pages newest first, 20 a page, like list-inbox-messages. wrap nests the reply the way the MCP connector does."""
    def __init__(self, messages, wrap=False, fail=None, http_404=False):
        self.messages = sorted(messages, key=lambda m: m["receivedAt"], reverse=True)
        self.wrap, self.fail, self.http_404, self.calls = wrap, fail, http_404, []

    def _page(self, args):
        page, limit = args.get("page", 1), args.get("limit", 20)
        rows = self.messages[(page - 1) * limit: page * limit]
        res = {"coverage": {}, "messages": rows,
               "pagination": {"page": page, "limit": limit, "total": len(self.messages),
                              "totalPages": -(-len(self.messages) // limit)}}
        return {"tool": "list-inbox-messages", "result": res} if self.wrap else res

    def call(self, tool, args):
        self.calls.append(("http", tool, args))
        if self.fail:
            raise self.fail
        if self.http_404:
            raise TsentaError(404, "unknown tool")
        return self._page(args)

    def call_mcp(self, tool, args):
        self.calls.append(("mcp", tool, args))
        return self._page(args)


class Pushes(list):
    def __init__(self, ok=True):
        super().__init__()
        self.ok = ok

    def __call__(self, title, body, priority):
        self.append((title, body, priority))
        return self.ok


class InboxAlertsTest(unittest.TestCase):
    def setUp(self):
        _, self.c = fresh_db()
        db.claim_once(self.c, "rejections_backfill", "v2", NOW)  # tests/watcher/test_rejections.py covers it

    def tick(self, client, pushes, now=NOW, env=None):
        ia.tick(self.c, now, lambda: client, pushes, env or {})

    def test_interview_offer_assessment_and_recruiter_mail_alert_with_company_and_role_only(self):
        client = Client([msg(1, "INTERVIEW", NOW - timedelta(hours=1), company="Acme", role="Solutions Engineer"),
                         msg(2, "ASSESSMENT", NOW - timedelta(hours=2)),
                         msg(3, "OFFER", NOW - timedelta(hours=3), company="Beta"),
                         msg(4, "RECRUITER_MESSAGE", NOW - timedelta(hours=4), needs_reply=True)])
        pushes = Pushes()
        self.tick(client, pushes)
        self.assertEqual(pushes, [("Recruiter message: example-co.test", "Email in the Tsenta inbox · needs a reply", "high"),
                                  ("Offer: Beta", "Email in the Tsenta inbox", "high"),
                                  ("Assessment: example-co.test", "Email in the Tsenta inbox", "high"),
                                  ("Interview: Acme", "Solutions Engineer", "high")])  # oldest first

    def test_needs_reply_alerts_in_other_categories_but_never_for_rejections_or_receipts(self):
        client = Client([msg(1, "GENERAL", NOW - timedelta(hours=1), needs_reply=True, company="Acme"),
                         msg(2, "REJECTION", NOW - timedelta(hours=1), needs_reply=True),
                         msg(3, "ACKNOWLEDGMENT", NOW - timedelta(hours=1), needs_reply=True),
                         msg(4, "REMINDER", NOW - timedelta(hours=1)),
                         msg(5, "INTERVIEW", NOW - timedelta(hours=1), direction="OUTBOUND")])
        pushes = Pushes()
        self.tick(client, pushes)
        self.assertEqual(pushes, [("Needs a reply: Acme", "Email in the Tsenta inbox · needs a reply", "default")])

    def test_no_subject_snippet_address_or_sender_name_in_pushes_or_logs(self):
        client = Client([msg(1, "INTERVIEW", NOW - timedelta(hours=1), needs_reply=True)])
        pushes = Pushes()
        with self.assertLogs("watcher.inbox_alerts", "INFO") as cm:
            self.tick(client, pushes)
        text = json.dumps(pushes) + "\n".join(cm.output) + json.dumps(ia.status(self.c, NOW))
        for bit in SECRET_BITS:
            self.assertNotIn(bit, text)

    def test_each_message_alerts_once(self):
        client = Client([msg(1, "INTERVIEW", NOW - timedelta(hours=1))])
        pushes = Pushes()
        self.tick(client, pushes)
        self.tick(client, pushes, now=NOW + timedelta(minutes=20))
        self.assertEqual(len(pushes), 1)

    def test_a_failed_push_is_tried_again_on_a_later_poll_even_after_newer_mail(self):
        client = Client([msg(1, "INTERVIEW", NOW - timedelta(hours=1))])
        self.tick(client, Pushes(ok=False))
        client.messages.insert(0, msg(2, "GENERAL", NOW + timedelta(hours=9)))  # newer mail moves nothing past it
        pushes = Pushes()
        self.tick(client, pushes, now=NOW + timedelta(hours=10))
        self.assertEqual([p[0] for p in pushes], ["Interview: example-co.test"])

    def test_polls_at_most_every_15_minutes(self):
        client = Client([])
        self.tick(client, Pushes())
        self.tick(client, Pushes(), now=NOW + timedelta(minutes=10))
        self.assertEqual(len(client.calls), 1)
        self.tick(client, Pushes(), now=NOW + timedelta(minutes=16))
        self.assertEqual(len(client.calls), 2)

    def test_first_poll_looks_back_three_days_only(self):
        client = Client([msg(1, "INTERVIEW", NOW - timedelta(days=2)), msg(2, "INTERVIEW", NOW - timedelta(days=4))])
        pushes = Pushes()
        self.tick(client, pushes)
        self.assertEqual(len(pushes), 1)
        self.assertEqual(client.calls[0][2]["sinceDays"], 3)

    def test_later_polls_read_pages_only_back_to_the_last_mail_seen(self):
        client = Client([msg(i, "GENERAL", NOW - timedelta(hours=1, minutes=15 * i)) for i in range(45)])
        self.tick(client, Pushes())
        self.assertEqual(len(client.calls), 3)  # 45 rows in the window: three pages
        client.messages.insert(0, msg(99, "GENERAL", NOW + timedelta(minutes=30)))
        client.calls.clear()
        self.tick(client, Pushes(), now=NOW + timedelta(minutes=40))
        self.assertEqual(len(client.calls), 1)  # the first page already reaches mail older than the overlap

    def test_wrapped_replies_and_the_mcp_fallback_work(self):
        pushes = Pushes()
        self.tick(Client([msg(1, "OFFER", NOW - timedelta(hours=1))], wrap=True), pushes)
        client = Client([msg(2, "OFFER", NOW - timedelta(hours=1))], http_404=True)
        self.tick(client, pushes, now=NOW + timedelta(minutes=20))
        self.assertEqual(len(pushes), 2)
        self.assertEqual([c[0] for c in client.calls], ["http", "mcp"])

    def test_a_reply_without_messages_is_an_error_not_a_quiet_inbox(self):
        class Odd(Client):
            def call(self, tool, args):
                return {"text": "something else"}
        self.tick(Odd([]), Pushes())
        st = ia.status(self.c, NOW)
        self.assertFalse(st["ok"])
        self.assertIn("no messages list", st["error"])

    def test_a_tsenta_error_is_recorded_by_status_code_only(self):
        self.tick(Client([], fail=TsentaError(500, "body with sam@example-co.test")), Pushes())
        st = ia.status(self.c, NOW)
        self.assertEqual((st["ok"], st["error"]), (False, "Tsenta HTTP 500"))

    def test_status_counts_what_the_last_poll_saw_and_sent(self):
        self.tick(Client([msg(1, "INTERVIEW", NOW - timedelta(hours=1)), msg(2, "REJECTION", NOW - timedelta(hours=1))]),
                  Pushes())
        st = ia.status(self.c, NOW)
        self.assertEqual((st["ok"], st["seen"], st["alerts"], st["alerts_24h"]), (True, 2, 1, 1))

    def test_switched_off_or_signed_out_does_nothing(self):
        client = Client([msg(1, "INTERVIEW", NOW - timedelta(hours=1))])
        self.tick(client, Pushes(), env={"INBOX_ALERTS": "0"})
        db.kv_set(self.c, "submit_pause", json.dumps({"reason": "signin", "until": None}))
        self.tick(client, Pushes())
        self.assertEqual(client.calls, [])

    def test_never_raises(self):
        def broken():
            raise RuntimeError("boom")
        with self.assertLogs("watcher.inbox_alerts", logging.ERROR):
            ia.tick(self.c, NOW, broken, Pushes(), {})


if __name__ == "__main__":
    unittest.main()
