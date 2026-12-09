import json
import unittest
from datetime import datetime, timedelta, timezone

from watcher import db, notify
from watcher.config import load_config
from watcher.digest import build_digest
from watcher.models import Decision, Posting

NOW = datetime(2026, 11, 21, 2, 0, tzinfo=timezone.utc)  # 8 pm Central on 2026-11-20
CFG = load_config(env={})


def P(i, title="Implementation Engineer", company="Acme", board="acme", ats="ashby", text="Build things."):
    return Posting(ats=ats, board=board, job_id=str(i), title=title, url=f"https://x/{i}", location="Remote - US",
                   workplace="Remote", published=NOW - timedelta(hours=2), comp=[], text=text, company=company)


class Recorder:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def __call__(self, url, data, headers):
        if self.fail:
            raise OSError("down")
        self.sent.append((url, json.loads(data), headers))
        return 200


class NotifyTest(unittest.TestCase):
    def test_push_payload(self):
        rec = Recorder()
        self.assertTrue(notify.push("topic123", "Héllo — title", "body", url="https://x", priority="high", post=rec))
        url, payload, headers = rec.sent[0]
        self.assertEqual(url, "https://ntfy.sh/")
        self.assertEqual(payload, {"topic": "topic123", "title": "Héllo — title", "message": "body", "priority": 4,
                                   "click": "https://x"})
        self.assertEqual(headers["Content-Type"], "application/json")

    def test_push_sends_the_ntfy_token_only_when_set(self):
        rec = Recorder()
        notify.push("t", "a", "b", post=rec, env={})
        self.assertNotIn("Authorization", rec.sent[0][2])
        notify.push("t", "a", "b", post=rec, env={"NTFY_TOKEN": "tk_test"})
        self.assertEqual(rec.sent[1][2]["Authorization"], "Bearer tk_test")

    def test_reach_alert_fields_only(self):
        rec = Recorder()
        p = P(1, title="Applied AI Architect", company="Kestrel", text="Call me at 555-0100, 123 Main St")
        notify.reach_alert(p, "t", post=rec)
        payload = rec.sent[0][1]
        self.assertEqual(payload["title"], "Reach list: Kestrel")
        self.assertEqual(payload["message"], "Applied AI Architect — Remote - US")
        self.assertEqual((payload["click"], payload["priority"]), ("https://x/1", 4))
        self.assertNotIn("555", json.dumps(payload))

    def test_push_failure_returns_false(self):
        self.assertFalse(notify.push("t", "a", "b", post=Recorder(fail=True)))

    def test_no_topic_returns_false(self):
        rec = Recorder()
        self.assertFalse(notify.push(None, "a", "b", post=rec))
        self.assertEqual(rec.sent, [])


def seeded(n_kept=3, backlog_reach=False):
    c = db.connect(":memory:")
    db.init_schema(c)
    t = NOW - timedelta(hours=3)
    for i in range(n_kept):
        p = P(i, company=f"Co{i}")
        db.upsert_posting(c, p, t, first_poll_of_board=False)
        db.save_decision(c, p, Decision(True, "", "A", "remote", 0, 100 - i * 0.01, False), t)
    old = P(9000, company="Backlogco")
    old.published = NOW - timedelta(days=9)
    db.upsert_posting(c, old, t, first_poll_of_board=True)
    db.save_decision(c, old, Decision(True, "", "A", "remote", 0, 999, False), t)
    drop = P(9001, title="Office Manager", company="Dropco")
    db.upsert_posting(c, drop, t, first_poll_of_board=False)
    db.save_decision(c, drop, Decision(False, "no_lane", None, None, 0, 0, False), t)
    if backlog_reach:
        r = P(9002, title="Partner Success Lead", company="Kestrel", board="kestrel", ats="greenhouse")
        r.published = NOW - timedelta(days=12)
        db.upsert_posting(c, r, t, first_poll_of_board=True)
        db.save_decision(c, r, Decision(False, "reach_alert", None, None, 0, 0, True), t)
    return c


class DigestTest(unittest.TestCase):
    def test_digest_sections_and_limit(self):
        c = seeded(n_kept=500)
        title, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertEqual(title, "Job watcher: 2026-11-20")
        for section in ("Seen:", "Dropped:", "Would tailor", "Reach alerts sent:", "Boards backed off:"):
            self.assertIn(section, body)
        self.assertIn("no_lane 1", body)
        self.assertLessEqual(len(body.encode()), 3800)
        self.assertIn("Co0 — Implementation Engineer — remote", body)

    def test_digest_excludes_backlog_from_would_tailor(self):
        title, body = build_digest(seeded(), NOW - timedelta(days=1), NOW, CFG)
        tailor = body.split("Would tailor")[1].split("\n\n")[0]
        self.assertNotIn("Backlogco", tailor)
        self.assertIn("Co0", tailor)

    def test_first_digest_lists_open_reach_roles_once(self):
        c = seeded(backlog_reach=True)
        _, first = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        _, second = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertIn("Reach-list roles already open: Kestrel — Partner Success Lead", first)
        self.assertNotIn("already open", second)


if __name__ == "__main__":
    unittest.main()


def with_tailored(c, rows):
    """rows: (i, state, fit, m, t). Adds skill-tailored jobs with an apply verdict, updated an hour before NOW."""
    for i, state, fit, m, t in rows:
        p = P(5000 + i, company=f"Tail{i}", title="Analytics Engineer")
        db.upsert_posting(c, p, NOW - timedelta(hours=3), first_poll_of_board=False)
        db.save_decision(c, p, Decision(True, "", "E", "remote", 0, 50, False), NOW - timedelta(hours=3))
        c.execute("INSERT INTO tailor_jobs (key, slug, state, engine, verdict, fit, coverage_m, coverage_t, updated_at) "
                  "VALUES (?, ?, ?, 'skill', 'apply', ?, ?, ?, ?)", (p.key, p.key.replace(":", "-"), state, fit, m, t,
                                                          db.iso(NOW - timedelta(hours=1))))
    c.commit()
    return c


class TailoredDigestTest(unittest.TestCase):
    def test_digest_lists_tailored_with_gate(self):
        c = with_tailored(seeded(), [(1, "done", 63, 17, 28), (2, "done", 30, 9, 30), (3, "stopped", None, None, None),
                                     (4, "failed_check", None, None, None)])
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        sec = body.split("Tailored (shadow)")[1].split("\n\n")[0]
        self.assertIn("fit 63 · 17/28 · S · Tail1 — Analytics Engineer · would apply", sec)
        self.assertIn("fit 30 · 9/30 · S · Tail2 — Analytics Engineer · below gate", sec)
        self.assertIn("Tail3 — Analytics Engineer · stopped", sec)
        self.assertIn("Tail4 — Analytics Engineer · failed check", sec)
        self.assertIn(": 4", body.split("Tailored (shadow)")[1].split("\n")[0])

    def test_digest_counts_failed_and_waiting(self):
        c = with_tailored(seeded(), [(1, "done", 63, 17, 28), (2, "failed", None, None, None)])
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertIn("Not tailored: 1 failed", body)

    def submissions(self, c, rows):
        """rows: (i, state, mode, status, reason). Tailored jobs Tail<i>, submitted or decided an hour before NOW."""
        with_tailored(c, [(i, "done", 60, 10, 20) for i, *_ in rows])
        t = db.iso(NOW - timedelta(hours=1))
        for i, state, mode, status, reason in rows:
            key = P(5000 + i).key
            c.execute("INSERT INTO submissions (key, state, mode, status, reason, decided_at, submitted_at, tracking_url) "
                      "VALUES (?,?,?,?,?,?,?, 'https://dashboard.example/track/1')",
                      (key, state, mode, status, reason, t, t if state == "submitted" else None))
        c.commit()
        return c

    def test_digest_lists_submitted_hand_and_skips(self):
        c = self.submissions(seeded(), [(1, "submitted", "live", "COMPLETED", None), (2, "manual", "live", None, None),
                                        (3, "skipped", "live", None, "cooldown"), (4, "skipped", "live", None, "low_fit"),
                                        (5, "skipped", "live", None, "cooldown"), (6, "unknown", "live", None, None)])
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertIn("Submitted: 1", body)
        self.assertIn("fit 60 · Tail1 — Analytics Engineer · COMPLETED", body)
        self.assertIn("Do by hand: Tail2 — Analytics Engineer; Tail6 — Analytics Engineer (check whether it went)", body)
        self.assertIn("Skipped before submit: cooldown 2, low_fit 1", body)
        self.assertNotIn("https://", body)

    def test_digest_shows_speed_from_posting_to_send(self):
        # Tail jobs are posted 2 hours before NOW and sent an hour before.
        c = self.submissions(seeded(), [(1, "submitted", "live", "COMPLETED", None), (2, "submitted", "live", "COMPLETED", None)])
        c.execute("UPDATE submissions SET submitted_at = ? WHERE key = ?", (db.iso(NOW - timedelta(minutes=110)), P(5002).key))
        c.commit()
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertIn("fit 60 · Tail1 — Analytics Engineer · COMPLETED · 60 min after posting", body)
        self.assertIn("Speed, posting to send: median 35 min, fastest 10 min, slowest 60 min", body)

    def test_digest_speed_skips_sends_with_no_posting_date(self):
        c = self.submissions(seeded(), [(1, "submitted", "live", "COMPLETED", None)])
        c.execute("UPDATE postings SET published = NULL WHERE key = ?", (P(5001).key,))
        c.commit()
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertIn("fit 60 · Tail1 — Analytics Engineer · COMPLETED", body)
        self.assertNotIn("after posting", body)
        self.assertNotIn("Speed", body)

    def test_digest_lists_live_failures_by_hand(self):
        c = self.submissions(seeded(), [(1, "failed", "live", None, None), (2, "failed", "dry_run", None, None)])
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertIn("Do by hand: Tail1 — Analytics Engineer (couldn't send)", body)
        self.assertNotIn("Tail2 — Analytics Engineer (couldn't send)", body)

    def test_digest_dry_run_section(self):
        c = self.submissions(seeded(), [(1, "dry_run", "dry_run", None, None)])
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertIn("Would submit (dry run): 1", body)
        self.assertIn("fit 60 · Tail1 — Analytics Engineer", body)

    def test_digest_shows_pause(self):
        from watcher import tsenta_auth
        c = seeded()
        tsenta_auth.set_pause(c, "signin")
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertIn("Submitting paused: Tsenta sign-in expired", body)

    def test_digest_limit_keeps_submit_sections(self):
        c = self.submissions(seeded(n_kept=300), [(i, "submitted", "live", "COMPLETED", None) for i in range(1, 19)])
        with_tailored(c, [(i, "done", 60, 10, 20) for i in range(100, 400)])
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertLessEqual(len(body.encode()), 3800)
        for section in ("Seen:", "Would tailor", "Tailored (shadow)", "Submitted: 18", "Boards backed off:"):
            self.assertIn(section, body)

    def test_digest_limit_with_many_tailored(self):
        c = with_tailored(seeded(n_kept=300), [(i, "done", 60, 10, 20) for i in range(300)])
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertLessEqual(len(body.encode()), 3800)
        for section in ("Seen:", "Would tailor", "Tailored (shadow)", "Boards backed off:"):
            self.assertIn(section, body)

    def test_digest_no_personal_data(self):
        import re
        c = with_tailored(seeded(), [(1, "done", 63, 17, 28)])
        _, body = build_digest(c, NOW - timedelta(days=1), NOW, CFG)
        self.assertNotIn("@", body)
        self.assertIsNone(re.search(r"\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}", body))
        self.assertIsNone(re.search(r"\$\s?\d", body))
