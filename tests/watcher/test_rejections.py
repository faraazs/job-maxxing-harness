import unittest
from datetime import datetime, timedelta, timezone

from tests.watcher.test_inbox_alerts import Client, Pushes, msg
from tests.watcher.test_main_api import fresh_db
from tests.watcher.test_notify_digest import P
from watcher import db, inbox_alerts as ia, rejections
from watcher.config import load_config
from watcher.digest import build_digest
from watcher.models import Decision

CFG = load_config(env={})
NOW = datetime(2026, 11, 23, 2, 0, tzinfo=timezone.utc)  # Sunday 8 pm Central on 2026-11-22
SECRET_BITS = ("Pat Example", "Sam Sample", "+1 555 010 0199", "sam@example-co.test", "me@example.test")


def sent(c, i, company, title, lane, ats="ashby", app_id=None, at=None):
    p = P(i, title=title, company=company, board=company.lower(), ats=ats)
    db.upsert_posting(c, p, NOW - timedelta(days=5), False)
    db.save_decision(c, p, Decision(keep=True, reason=None, lane=lane, loc_key="remote_us", ghost=0, rank=1.0, alert=False), NOW - timedelta(days=5))
    c.execute("INSERT INTO submissions (key, state, mode, app_id, submitted_at, decided_at) VALUES (?, 'submitted', 'live', ?, ?, ?)",
              (p.key, app_id, db.iso(at or NOW - timedelta(days=3)), db.iso(at or NOW - timedelta(days=3))))
    c.commit()
    return p


class RejectionsTest(unittest.TestCase):
    def setUp(self):
        _, self.c = fresh_db()

    def test_company_comes_from_the_application_a_team_name_or_the_domain_never_a_person(self):
        self.assertEqual(rejections.company_of(msg(1, "REJECTION", NOW, company="Acme")), "Acme")
        m = msg(2, "REJECTION", NOW, sender="no-reply@ashbyhq.com")
        for name, want in (("Openly Hiring Team", "Openly"), ("Team Junction", "Junction"), ("Tracebit Talent", "Tracebit"),
                           ("Careers at Omnea", "Omnea"), ("vivenu GmbH", "vivenu GmbH"), ("Renier, Ivana", "unknown")):
            self.assertEqual(rejections.company_of({**m, "fromName": name}), want, name)
        self.assertEqual(rejections.company_of({**m, "fromName": None, "from": "noreply@renttherunway.com"}), "renttherunway")
        self.assertEqual(rejections.company_of({**m, "fromName": "Sam Sample", "from": "updates@myprivatemail.io"}), "unknown")

    def test_a_rejection_is_matched_to_our_send_by_application_id_then_company(self):
        a = sent(self.c, 1, "Acme", "Implementation Engineer", "A", app_id="a1")
        b = sent(self.c, 2, "Beta", "GTM Engineer", "C", ats="lever")
        self.assertTrue(rejections.record(self.c, msg(1, "REJECTION", NOW, company="Acme", role="Implementation Engineer"), NOW))
        self.assertTrue(rejections.record(self.c, msg(5, "REJECTION", NOW, company="Beta"), NOW))
        self.assertFalse(rejections.record(self.c, msg(1, "REJECTION", NOW, company="Acme"), NOW))  # once
        self.assertFalse(rejections.record(self.c, msg(6, "INTERVIEW", NOW, company="Acme"), NOW))
        rows = {r["company"]: r for r in self.c.execute("SELECT * FROM rejections")}
        self.assertEqual((rows["Acme"]["key"], rows["Acme"]["lane"], rows["Acme"]["ats"]), (a.key, "A", "ashby"))
        self.assertEqual((rows["Beta"]["key"], rows["Beta"]["lane"], rows["Beta"]["ats"]), (b.key, "C", "lever"))
        self.assertIn(rows["Acme"]["size"], ("small", "larger"))

    def test_an_unmatched_rejection_takes_its_lane_from_the_title_and_ats_from_the_sender(self):
        m = {**msg(1, "REJECTION", NOW, company="Gamma", role="Solutions Engineer"), "from": "no-reply@hire.lever.co"}
        rejections.record(self.c, m, NOW)
        r = self.c.execute("SELECT * FROM rejections").fetchone()
        self.assertEqual((r["key"], r["lane"], r["ats"], r["size"]), (None, "B", "lever", None))

    def test_nothing_personal_is_stored(self):
        rejections.record(self.c, msg(1, "REJECTION", NOW, company="Acme", role="Solutions Engineer"), NOW)
        row = " ".join(str(v) for v in self.c.execute("SELECT * FROM rejections").fetchone())
        for bit in SECRET_BITS:
            self.assertNotIn(bit, row)

    def test_the_inbox_poll_logs_rejections_and_backfills_90_days_once(self):
        old = msg(9, "REJECTION", NOW - timedelta(days=20), company="Old Co")
        client = Client([msg(1, "REJECTION", NOW - timedelta(hours=1), company="Acme"), old])
        pushes = Pushes()
        ia.tick(self.c, NOW, lambda: client, pushes, {})
        self.assertEqual(pushes, [])  # rejections never push
        names = {r[0] for r in self.c.execute("SELECT company FROM rejections")}
        self.assertEqual(names, {"Acme", "Old Co"})
        backfills = [c for c in client.calls if c[2].get("category") == "REJECTION"]
        self.assertEqual(backfills[0][2]["sinceDays"], 90)
        n = len(client.calls)
        ia.tick(self.c, NOW + timedelta(minutes=20), lambda: client, pushes, {})
        self.assertFalse([c for c in client.calls[n:] if c[2].get("category") == "REJECTION"])

    def test_digest_lists_the_days_rejections_and_sunday_adds_the_weekly_breakdown(self):
        sent(self.c, 1, "Acme", "Implementation Engineer", "A", app_id="a1", at=NOW - timedelta(days=4))
        sent(self.c, 2, "Beta", "GTM Engineer", "C", at=NOW - timedelta(days=2))
        rejections.record(self.c, msg(1, "REJECTION", NOW - timedelta(hours=3), company="Acme", role="Implementation Engineer"), NOW)
        rejections.record(self.c, msg(2, "REJECTION", NOW - timedelta(days=3), company="Beta", role="GTM Engineer"), NOW)
        _, body = build_digest(self.c, NOW - timedelta(hours=24), NOW, CFG, limit=20000)
        self.assertIn("Rejections today: 1\n- Acme — Implementation Engineer", body)
        self.assertIn("Last 7 days: 2 rejections", body)
        self.assertIn("Weekly rejection breakdown", body)
        self.assertIn("By lane: ", body)
        self.assertIn("of 1 sent", body)
        self.assertIn("Days from send to rejection: median", body)
        _, monday = build_digest(self.c, NOW, NOW + timedelta(days=1), CFG, limit=20000)
        self.assertNotIn("Weekly rejection breakdown", monday)
        self.assertIn("Rejections today: 0", monday)
        for bit in SECRET_BITS:
            self.assertNotIn(bit, body)

    def test_status_counts_only(self):
        rejections.record(self.c, msg(1, "REJECTION", NOW - timedelta(hours=3), company="Acme", role="Solutions Engineer"), NOW)
        st = rejections.status(self.c, NOW)
        self.assertEqual((st["total"], st["last_7d"], st["last_7d_by_lane"]), (1, 1, {"B": 1}))


if __name__ == "__main__":
    unittest.main()
