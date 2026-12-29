import json
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path
from threading import Thread

from tests.watcher.test_main_api import NOW, fresh_db
from watcher import db, followups as fu
from watcher.api import make_server


def item(thread, kind, company="Acme", message=None):
    d = {"thread": thread, "message": message or f"{thread}m1", "kind": kind}
    if company is not None:
        d["company"] = company
    return d


class Pushes(list):
    def __init__(self, ok=True):
        super().__init__()
        self.ok = ok

    def __call__(self, title, body, priority):
        self.append((title, body, priority))
        return self.ok


class ValidateTest(unittest.TestCase):
    def ok(self, payload):
        items, err = fu.validate(payload)
        self.assertIsNone(err)
        return items

    def bad(self, payload):
        items, err = fu.validate(payload)
        self.assertIsNone(items)
        self.assertTrue(err)
        return err

    def test_accepts_the_known_kinds(self):
        items = self.ok({"items": [item("t1aaaa", "interview"), item("t2aaaa", "skip", company=None),
                                   item("t3aaaa", "assessment", "23andMe"), item("t4aaaa", "offer", "O'Reilly Media")]})
        self.assertEqual([i["kind"] for i in items], ["interview", "skip", "assessment", "offer"])

    def test_rejects_unknown_kinds_extra_fields_and_free_text(self):
        self.bad({"items": [item("t1aaaa", "urgent")]})
        self.bad({"items": [dict(item("t1aaaa", "interview"), subject="Re: next steps")]})
        self.bad({"items": [], "note": "hello"})
        self.bad({"items": "t1aaaa"})
        self.bad([item("t1aaaa", "interview")])
        self.bad({"items": [item("t1aaaa", "interview", company=None)]})  # only a skip may leave out the company
        self.bad({"items": [item("t1/../x", "interview")]})
        self.bad({"items": [item("t1aaaa", "interview") for _ in range(51)]})

    def test_rejects_company_text_that_could_carry_contact_details(self):
        for company in ("sam@example-co.test", "Call 555 010 0199", "x" * 61, "", "Acme\nCall me", "https://evil.test"):
            self.bad({"items": [item("t1aaaa", "interview", company)]})

    def test_an_error_names_the_field_and_never_echoes_the_value(self):
        err = self.bad({"items": [item("t1aaaa", "interview"), item("t2aaaa", "question", "sam@example-co.test")]})
        self.assertIn("items[1].company", err)
        self.assertNotIn("sam@", err)


class RequestsTest(unittest.TestCase):
    """Steps only the user can do stay open, with reminders, until they're done."""
    URL = "https://watcher.example"

    def setUp(self):
        _, self.c = fresh_db()
        self.pushes = Pushes()

    def record(self, items, hours=0):
        return fu.record(self.c, NOW + timedelta(hours=hours), items, self.pushes, self.URL)

    def tick(self, hours):
        return fu.remind_tick(self.c, NOW + timedelta(hours=hours), self.pushes, self.URL)

    def due(self, hours):
        return f"{(NOW + timedelta(hours=hours)).astimezone(fu.TZ):%Y-%m-%dT%H:%M}"

    def token(self):
        return self.pushes[-1][1].rsplit("/done/", 1)[1]

    def test_a_72_hour_request_is_reminded_at_48_24_and_6_hours_then_expires(self):
        self.record([dict(item("t1aaaa", "assessment"), due=self.due(72))])
        self.assertIn("due ", self.pushes[0][1])
        self.assertIn(self.URL + "/done/", self.pushes[0][1])
        sent = [h for h in range(1, 80) if self.tick(h)]
        self.assertEqual(sent, [24, 48, 66])
        self.assertEqual(self.pushes[-1][0::2], ("Still open: Acme", "high"))
        self.assertEqual(fu.status(self.c, NOW + timedelta(hours=80))["requests_expired_7d"], 1)

    def test_a_short_deadline_does_not_remind_at_once(self):
        self.record([dict(item("t1aaaa", "task"), due=self.due(20))])
        self.assertEqual([h for h in range(1, 30) if self.tick(h)], [14])

    def test_an_undated_request_is_reminded_twice(self):
        self.record([item("t1aaaa", "scheduling_link")])
        self.assertEqual([h for h in range(1, 400) if self.tick(h)], [48, 120])
        self.assertEqual(fu.status(self.c, NOW)["requests_open"], 1)

    def test_the_link_stops_the_reminders_and_an_unknown_one_does_nothing(self):
        self.record([item("t1aaaa", "task")])
        self.assertFalse(fu.mark_done(self.c, NOW, "x" * 32))
        self.assertTrue(fu.mark_done(self.c, NOW, self.token()))
        self.assertEqual([self.tick(h) for h in (48, 120)], [0, 0])

    def test_a_reminder_from_the_employer_replaces_the_row_and_keeps_its_deadline(self):
        self.record([dict(item("t1aaaa", "assessment"), due=self.due(72))])
        self.record([item("t1aaaa", "assessment", message="t1aaaam2")], hours=30)
        rows = fu.handled(self.c, NOW)["open"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(db.parse(rows[0]["due"]), NOW + timedelta(hours=72))

    def test_mail_that_shows_it_is_finished_closes_it(self):
        self.record([item("t1aaaa", "assessment")])
        self.record([dict(item("t2aaaa", "skip", None), closes="t1aaaa")], hours=1)
        self.assertEqual(fu.handled(self.c, NOW)["open"], [])

    def test_a_failed_reminder_is_tried_again(self):
        self.record([item("t1aaaa", "task")])
        self.pushes.ok = False
        self.assertEqual(self.tick(48), 0)
        self.pushes.ok = True
        self.assertEqual(self.tick(49), 1)

    def test_rows_from_before_tracking_get_no_reminders(self):
        self.c.execute(fu.SCHEMA)
        self.c.execute("INSERT INTO followups VALUES ('t1aaaa', 'm1aaaa', 'task', 'Acme', ?, ?)", (db.iso(NOW), db.iso(NOW)))
        self.assertEqual([self.tick(h) for h in (48, 120)], [0, 0])

    def test_posting_steps_are_emailed_once_by_the_scheduler_only(self):
        args = (self.c, NOW, "ashby|acme|1", "Acme", "AI Engineer", "https://jobs.example/1")
        self.assertFalse(fu.add_steps(*args, ["nonsense"]))
        self.assertTrue(fu.add_steps(*args, ["email_person", "extra_form"]))
        self.assertFalse(fu.add_steps(*args, ["email_person"]))
        self.record([])
        self.assertEqual(self.pushes, [])
        self.assertEqual(self.tick(1), 1)
        title, body, _ = self.pushes[0]
        self.assertEqual(title, "Extra step: Acme")
        self.assertIn("in your own words", body)
        self.assertIn("https://jobs.example/1", body)
        self.assertEqual(self.tick(2), 0)

    def test_validate_checks_due_and_closes_and_refuses_the_watchers_own_kind(self):
        good, _ = fu.validate({"items": [dict(item("t1aaaa", "task"), due="2026-12-22T17:00")]})
        self.assertEqual(good[0]["due"], "2026-12-22T17:00")
        for bad in (dict(item("t1aaaa", "skip"), due="2026-12-22T17:00"), dict(item("t1aaaa", "task"), due="Friday"),
                    dict(item("t1aaaa", "task"), due="2026-13-22T17:00"), dict(item("t1aaaa", "skip"), closes="a b"),
                    item("t1aaaa", "posting_step")):
            self.assertIsNone(fu.validate({"items": [bad]})[0])


class RecordTest(unittest.TestCase):
    def setUp(self):
        _, self.c = fresh_db()

    def record(self, items, push, now=NOW):
        return fu.record(self.c, now, items, push)

    def test_drafts_and_actions_push_once_with_the_watchers_own_text(self):
        pushes = Pushes()
        items = [item("t1aaaa", "interview"), item("t2aaaa", "assessment", "Beta"), item("t3aaaa", "skip", None)]
        out = self.record(items, pushes)
        self.assertEqual(pushes, [("Draft ready: Acme", "Interview scheduling reply drafted in Gmail", "high"),
                                  ("Action needed: Beta", "An assessment or take-home to complete", "high")])
        self.assertEqual(out, {"recorded": 3, "pushed": 2, "pending": 0})
        self.record(items, pushes, now=NOW + timedelta(hours=1))
        self.assertEqual(len(pushes), 2)

    def test_a_new_message_in_a_handled_thread_pushes_again(self):
        pushes = Pushes()
        self.record([item("t1aaaa", "question")], pushes)
        self.record([item("t1aaaa", "interview", message="t1aaaam2")], pushes, now=NOW + timedelta(hours=1))
        self.assertEqual([p[0] for p in pushes], ["Draft ready: Acme", "Draft ready: Acme"])

    def test_a_failed_push_is_retried_on_the_next_call(self):
        out = self.record([item("t1aaaa", "offer")], Pushes(ok=False))
        self.assertEqual(out["pending"], 1)
        pushes = Pushes()
        out = self.record([], pushes, now=NOW + timedelta(hours=1))
        self.assertEqual([p[0] for p in pushes], ["Action needed: Acme"])
        self.assertEqual(out, {"recorded": 0, "pushed": 1, "pending": 0})

    def test_pushes_are_capped_per_call_and_the_rest_go_next_time(self):
        pushes = Pushes()
        self.record([item(f"t{i}aaaa", "question", f"Co {chr(65 + i)}") for i in range(7)], pushes)
        self.assertEqual(len(pushes), fu.MAX_PUSHES)
        self.record([], pushes, now=NOW + timedelta(hours=1))
        self.assertEqual(len(pushes), 7)

    def test_a_push_that_waited_over_a_day_is_dropped(self):
        self.record([item("t1aaaa", "question"), item("t2aaaa", "offer")], Pushes(ok=False))
        pushes = Pushes()
        self.record([], pushes, now=NOW + timedelta(hours=25))
        self.assertEqual([p[0] for p in pushes], ["Action needed: Acme"])  # a step only the user can do is never dropped

    def test_handled_lists_each_threads_messages_from_the_last_week(self):
        self.record([item("t1aaaa", "skip", None), item("t2aaaa", "question")], Pushes(), now=NOW - timedelta(days=8))
        self.record([item("t3aaaa", "skip", None), item("t3aaaa", "question", message="t3aaaam2")], Pushes())
        self.assertEqual(fu.handled(self.c, NOW)["handled"], {"t3aaaa": ["t3aaaam1", "t3aaaam2"]})

    def test_status_counts_the_day_and_an_empty_call_is_a_heartbeat(self):
        self.assertIsNone(fu.status(self.c, NOW)["last_run_at"])
        self.record([item("t1aaaa", "interview"), item("t2aaaa", "assessment"), item("t3aaaa", "skip", None)],
                    Pushes(ok=False))
        later = NOW + timedelta(hours=2)
        self.record([], Pushes(ok=False), now=later)
        st = fu.status(self.c, later)
        self.assertEqual(st, {"last_run_at": db.iso(later), "handled_24h": 3, "drafts_24h": 1, "replies_sent_24h": 0, "actions_24h": 1,
                              "pushed_24h": 0, "pending": 2, "requests_open": 1, "requests_expired_7d": 0})


class FollowupsApiTest(unittest.TestCase):
    FULL, BATCH = "full-token", "batch-token"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / "w.db"
        conn = db.connect(str(path))
        db.init_schema(conn)
        conn.close()
        self.pushes = Pushes()
        self.srv = make_server(str(path), self.FULL, 0, batch_token=self.BATCH, public_url="https://watcher.example", push=self.pushes)
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def call(self, method, path, token=None, body=None):
        req = urllib.request.Request(self.base + path, data=body, method=method)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_the_batch_token_opens_followups_but_still_not_status(self):
        self.assertEqual(self.call("GET", "/v1/followups")[0], 401)
        self.assertEqual(self.call("PUT", "/v1/followups", body=b"{}")[0], 401)
        code, body = self.call("GET", "/v1/followups", self.BATCH)
        self.assertEqual((code, json.loads(body)["handled"]), (200, {}))
        self.assertEqual(self.call("GET", "/v1/status", self.BATCH)[0], 401)
        self.assertEqual(self.call("GET", "/v1/followups", self.FULL)[0], 200)

    def test_the_done_link_needs_no_sign_in_and_only_the_button_closes_it(self):
        self.call("PUT", "/v1/followups", self.BATCH, json.dumps({"items": [item("t1aaaa", "task")]}).encode())
        still_open = lambda: json.loads(self.call("GET", "/v1/followups", self.BATCH)[1])["open"]
        path = "/done/" + self.pushes[0][1].rsplit("/done/", 1)[1]
        self.assertEqual(self.call("GET", path)[0], 200)
        self.assertEqual(len(still_open()), 1)  # a mail scanner that opens the link changes nothing
        self.assertEqual(self.call("POST", "/done/" + "x" * 32, body=b"")[0], 404)
        self.assertEqual(self.call("POST", "/v1/followups", body=b"")[0], 404)
        self.assertEqual(self.call("POST", path, body=b"")[0], 200)
        self.assertEqual(still_open(), [])

    def test_put_records_pushes_and_shows_on_status(self):
        body = json.dumps({"items": [item("t1aaaa", "interview")]}).encode()
        code, out = self.call("PUT", "/v1/followups", self.BATCH, body)
        self.assertEqual((code, json.loads(out)), (200, {"recorded": 1, "pushed": 1, "pending": 0}))
        self.assertEqual(self.pushes, [("Draft ready: Acme", "Interview scheduling reply drafted in Gmail", "high")])
        handled = json.loads(self.call("GET", "/v1/followups", self.BATCH)[1])["handled"]
        self.assertEqual(handled, {"t1aaaa": ["t1aaaam1"]})
        st = json.loads(self.call("GET", "/v1/status", self.FULL)[1])["followups"]
        self.assertEqual((st["handled_24h"], st["pushed_24h"]), (1, 1))

    def test_put_refuses_bad_json_and_free_text(self):
        self.assertEqual(self.call("PUT", "/v1/followups", self.BATCH, b"not json")[0], 400)
        body = json.dumps({"items": [dict(item("t1aaaa", "interview"), snippet="Call me")]}).encode()
        code, out = self.call("PUT", "/v1/followups", self.BATCH, body)
        self.assertEqual(code, 400)
        self.assertNotIn("Call me", out)
        self.assertEqual(self.pushes, [])


if __name__ == "__main__":
    unittest.main()
