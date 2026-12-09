from types import SimpleNamespace
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from watcher import db
from watcher.models import Board, Decision, Posting

NOW = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)


def P(job_id="1", title="Solutions Engineer", published=NOW - timedelta(hours=3), text="Build demos.", location="Remote - US",
      company="Acme", board="acme"):
    return Posting(ats="ashby", board=board, job_id=job_id, title=title, url=f"https://x/{job_id}", location=location,
                   workplace="Remote", published=published, comp=[], text=text, company=company)


def fresh():
    conn = db.connect(":memory:")
    db.init_schema(conn)
    return conn


class DbTest(unittest.TestCase):
    def test_new_then_seen(self):
        c = fresh()
        self.assertFalse(db.is_known(c, P().key))
        s1 = db.upsert_posting(c, P(), NOW, first_poll_of_board=False)
        s2 = db.upsert_posting(c, P(), NOW + timedelta(minutes=5), first_poll_of_board=False)
        self.assertTrue(s1.is_new)
        self.assertFalse(s2.is_new)
        self.assertEqual(s2.first_seen, NOW)
        self.assertTrue(db.is_known(c, P().key))

    def test_backlog_on_first_poll(self):
        s = db.upsert_posting(fresh(), P(published=NOW - timedelta(days=5)), NOW, first_poll_of_board=True)
        self.assertTrue(s.backlog)
        self.assertFalse(s.is_new)

    def test_fresh_on_first_poll_is_new(self):
        s = db.upsert_posting(fresh(), P(published=NOW - timedelta(hours=3)), NOW, first_poll_of_board=True)
        self.assertFalse(s.backlog)
        self.assertTrue(s.is_new)

    def test_repost_detected(self):
        c = fresh()
        db.upsert_posting(c, P(job_id="1"), NOW - timedelta(days=20), first_poll_of_board=False)
        db.mark_missing_closed(c, Board("ashby", "acme"), set(), NOW - timedelta(days=10))
        s = db.upsert_posting(c, P(job_id="2", text="Different words now."), NOW, first_poll_of_board=False)
        self.assertEqual(s.repost_count, 1)

    def test_duplicate_detected(self):
        c = fresh()
        db.upsert_posting(c, P(job_id="1", location="Remote - US"), NOW, first_poll_of_board=False)
        s = db.upsert_posting(c, P(job_id="2", location="Remote - US"), NOW, first_poll_of_board=False)
        self.assertEqual(s.duplicate_of, P(job_id="1").key)

    def test_claim_once_idempotent(self):
        path = Path(tempfile.mkdtemp()) / "w.db"
        c = db.connect(path)
        db.init_schema(c)
        self.assertTrue(db.claim_once(c, "reach", "k1", NOW))
        self.assertFalse(db.claim_once(c, "reach", "k1", NOW))
        c.close()
        c2 = db.connect(path)
        db.init_schema(c2)
        self.assertFalse(db.claim_once(c2, "reach", "k1", NOW))

    def test_a_file_db_syncs_at_checkpoints_not_every_commit(self):
        # WAL with synchronous=NORMAL: a commit no longer waits for an fsync, so the many small commits stay cheap.
        c = db.connect(Path(tempfile.mkdtemp()) / "w.db")
        self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.assertEqual(c.execute("PRAGMA synchronous").fetchone()[0], 1)

    def test_mark_missing_closed(self):
        c = fresh()
        db.upsert_posting(c, P(job_id="1"), NOW, first_poll_of_board=False)
        db.upsert_posting(c, P(job_id="2", title="Implementation Engineer"), NOW, first_poll_of_board=False)
        self.assertEqual(db.mark_missing_closed(c, Board("ashby", "acme"), {"1"}, NOW), 1)
        self.assertEqual(db.identical_open_reqs(c, "Acme", "implementation engineer"), 0)
        self.assertEqual(db.identical_open_reqs(c, "Acme", "solutions engineer"), 1)

    def test_decisions_and_cooldown(self):
        c = fresh()
        p = P()
        db.upsert_posting(c, p, NOW, first_poll_of_board=False)
        db.save_decision(c, p, Decision(True, "", "B", "remote", 0, 1.0, False), NOW)
        rows = db.decisions_between(c, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
        self.assertEqual([(r["key"], r["lane"], r["keep"]) for r in rows], [(p.key, "B", 1)])
        self.assertFalse(db.in_cooldown(c, "Acme", NOW, 90, 1))
        db.record_application(c, p, NOW - timedelta(days=30), "submitted", None)
        self.assertTrue(db.in_cooldown(c, "ACME", NOW, 90, 1))
        self.assertFalse(db.in_cooldown(c, "ACME", NOW, 90, 2))  # two per company: one send leaves a slot
        db.record_application(c, SimpleNamespace(key="other", company="Acme"), NOW - timedelta(days=10), "submitted", None)
        self.assertTrue(db.in_cooldown(c, "ACME", NOW, 90, 2))
        self.assertFalse(db.in_cooldown(c, "Acme", NOW + timedelta(days=61), 90, 2))  # the older send has aged out

    def test_schema_idempotent(self):
        c = fresh()
        db.init_schema(c)
        db.init_schema(c)


if __name__ == "__main__":
    unittest.main()
