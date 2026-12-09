import json
import unittest
from datetime import timedelta

from tests.watcher.test_main_api import CFG, FLAGS, NOW, SAL, fresh_db, kept_posting
from watcher import db, main, watchlist
from watcher.http import HostLimiter
from watcher.models import Board, Posting


class PostingTextTest(unittest.TestCase):
    def test_store_and_prune(self):
        _, c = fresh_db()
        for i, closed in [("old", NOW - timedelta(days=31)), ("recent", NOW - timedelta(days=29)), ("open", None)]:
            p = kept_posting(i)
            db.upsert_posting(c, p, NOW - timedelta(days=40), False)
            db.store_text(c, p.key, "text " + i, ["Q?"], NOW - timedelta(days=40))
            if closed:
                c.execute("UPDATE postings SET closed_at=? WHERE key=?", (db.iso(closed), p.key))
        self.assertEqual(db.prune_text(c, NOW), 1)
        left = sorted(r["key"] for r in c.execute("SELECT key FROM posting_text"))
        self.assertEqual(left, ["ashby:acme:open", "ashby:acme:recent"])
        row = c.execute("SELECT text, questions FROM posting_text WHERE key='ashby:acme:open'").fetchone()
        self.assertEqual((row["text"], json.loads(row["questions"])), ("text open", ["Q?"]))

    def test_text_stored_only_for_kept_non_backlog(self):
        _, c = fresh_db()
        watchlist.record_poll(c, Board("ashby", "acme"), 200, NOW - timedelta(hours=2))  # not a first poll
        kept = kept_posting("k")
        dropped = Posting(ats="ashby", board="acme", job_id="d", title="Barista", url="https://x/d",
                          location="Remote - US", workplace="Remote", published=NOW - timedelta(hours=1), comp=SAL,
                          text="Make coffee.", company="acme")
        main.process_board(c, Board("ashby", "acme"), HostLimiter(0.0), CFG, FLAGS, NOW, "t",
                           list_board=lambda b, lim: (200, [kept, dropped]))
        # A brand-new board's first poll: a posting older than 48 hours is backlog even if the rules keep it.
        backlog = kept_posting("b", published=NOW - timedelta(days=5))
        backlog.board, backlog.company, backlog.text = "fresh", "freshco", "Own integrations end to end. 2+ years."
        main.process_board(c, Board("ashby", "fresh"), HostLimiter(0.0), CFG, FLAGS, NOW, "t",
                           list_board=lambda b, lim: (200, [backlog]))
        keys = [r["key"] for r in c.execute("SELECT key FROM posting_text")]
        self.assertEqual(keys, ["ashby:acme:k"])
        # The left-out ones were left out for the right reason: one dropped by the rules, one kept but backlog.
        keep = {r["key"]: r["keep"] for r in c.execute("SELECT key, keep FROM decisions")}
        self.assertEqual((keep["ashby:acme:k"], keep["ashby:acme:d"], keep["ashby:fresh:b"]), (1, 0, 1))
        self.assertEqual(c.execute("SELECT backlog FROM postings WHERE key='ashby:fresh:b'").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
