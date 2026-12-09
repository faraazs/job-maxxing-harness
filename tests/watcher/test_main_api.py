import dataclasses
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Thread
from unittest import mock

from watcher import db, main, tailor_queue, watchlist
from watcher.api import make_server
from watcher.config import load_config
from watcher.http import HostLimiter
from watcher.master import MasterFlags
from watcher.models import Board, Posting

NOW = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)
CFG = load_config(env={})
FLAGS = MasterFlags(False, None)
SAL = [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 120000, "maxValue": 150000}]


def kept_posting(i="1", published=NOW - timedelta(hours=1)):
    return Posting(ats="ashby", board="acme", job_id=i, title="Implementation Engineer", url=f"https://x/{i}",
                   location="Remote - US", workplace="Remote", published=published, comp=SAL,
                   text="Build integrations. 3+ years of experience.", company="acme")


def reach_posting(published):
    return Posting(ats="greenhouse", board="kestrel", job_id="77", title="Technical Deployment Lead",
                   url="https://x/77", location="New York City, NY", workplace="", published=published, comp=[],
                   text=None, company="Kestrel")


class Pushes:
    def __init__(self):
        self.sent = []

    def __call__(self, url, data, headers):
        self.sent.append(json.loads(data))
        return 200


def fresh_db():
    path = Path(tempfile.mkdtemp()) / "w.db"
    c = db.connect(path)
    db.init_schema(c)
    return path, c


class ProcessBoardTest(unittest.TestCase):
    def run_board(self, c, board, posts, pushes, now=NOW):
        detail = lambda b, jid, lim: (200, next(p for p in posts if p.job_id == jid).__class__(
            **{**next(p for p in posts if p.job_id == jid).__dict__, "text": "Lead deployments for customers."}))
        return main.process_board(c, board, HostLimiter(0.0), CFG, FLAGS, now, "topic",
                                  list_board=lambda b, lim: (200, list(posts)), detail=detail, post=pushes)

    def test_process_board_end_to_end(self):
        _, c = fresh_db()
        pushes = Pushes()
        watchlist.record_poll(c, Board("greenhouse", "kestrel"), 200, NOW - timedelta(hours=2))
        watchlist.record_poll(c, Board("ashby", "acme"), 200, NOW - timedelta(hours=2))
        out = self.run_board(c, Board("ashby", "acme"), [kept_posting()], pushes)
        self.assertEqual((out["listed"], out["kept"]), (1, 1))
        r = self.run_board(c, Board("greenhouse", "kestrel"), [reach_posting(NOW - timedelta(hours=1))], pushes)
        self.run_board(c, Board("greenhouse", "kestrel"), [reach_posting(NOW - timedelta(hours=1))], pushes,
                       now=NOW + timedelta(minutes=5))
        self.assertEqual(r["alerts"], 1)
        self.assertEqual([p["title"] for p in pushes.sent], ["Reach list: Kestrel"])
        row = c.execute("SELECT keep, reason FROM decisions WHERE key='ashby:acme:1'").fetchone()
        self.assertEqual((row["keep"], row["reason"]), (1, ""))

    def test_backlog_reach_posting_stays_silent(self):
        _, c = fresh_db()
        pushes = Pushes()
        self.run_board(c, Board("greenhouse", "kestrel"), [reach_posting(NOW - timedelta(days=10))], pushes)
        self.assertEqual(pushes.sent, [])
        row = c.execute("SELECT reason FROM decisions").fetchone()
        self.assertEqual(row["reason"], "reach_alert")

    def test_missing_postings_closed(self):
        _, c = fresh_db()
        self.run_board(c, Board("ashby", "acme"), [kept_posting("1"), kept_posting("2")], Pushes())
        self.run_board(c, Board("ashby", "acme"), [kept_posting("1")], Pushes(), now=NOW + timedelta(minutes=5))
        closed = c.execute("SELECT key FROM postings WHERE closed_at IS NOT NULL").fetchall()
        self.assertEqual([r["key"] for r in closed], ["ashby:acme:2"])


class EmptyListingTest(unittest.TestCase):
    """A 200 with no jobs from a board that has open postings is far more often a hiccup than every job closing at
    once, so it counts as a board failure and closes nothing, until it repeats."""

    def setUp(self):
        _, self.c = fresh_db()
        self.board = Board("ashby", "acme")

    def poll(self, posts, now):
        return main.process_board(self.c, self.board, HostLimiter(0.0), CFG, FLAGS, now, None,
                                  list_board=lambda b, lim: (200, list(posts)), detail=lambda *a: (404, None), post=Pushes())

    def closed(self):
        return self.c.execute("SELECT COUNT(*) FROM postings WHERE closed_at IS NOT NULL").fetchone()[0]

    def fails(self):
        return self.c.execute("SELECT fail_count FROM boards").fetchone()[0]

    def test_an_empty_listing_closes_nothing(self):
        self.poll([kept_posting("1"), kept_posting("2")], NOW)
        out = self.poll([], NOW + timedelta(minutes=5))
        self.assertTrue(watchlist.is_board_failure(out["status"]))
        self.assertFalse(watchlist.is_host_failure(out["status"]))
        self.assertEqual((self.closed(), self.fails()), (0, 1))
        self.poll([kept_posting("1"), kept_posting("2")], NOW + timedelta(minutes=10))
        self.assertEqual((self.closed(), self.fails()), (0, 0))

    def test_the_third_empty_listing_in_a_row_is_believed(self):
        # A board that really took every job down closes them, and isn't backed off to daily polling for it.
        self.poll([kept_posting("1")], NOW)
        for i in range(1, 3):
            self.poll([], NOW + timedelta(minutes=5 * i))
            self.assertEqual(self.closed(), 0)
        out = self.poll([], NOW + timedelta(minutes=15))
        self.assertEqual((out["status"], self.closed(), self.fails()), (200, 1, 0))

    def test_an_empty_listing_with_nothing_open_is_fine(self):
        out = self.poll([], NOW)
        self.assertEqual(out["status"], 200)
        self.assertEqual(tuple(self.c.execute("SELECT fail_count, last_status FROM boards").fetchone()), (0, 200))


class FirstPollTest(unittest.TestCase):
    def test_failed_first_poll_then_success_marks_backlog(self):
        _, c = fresh_db()
        pushes = Pushes()
        board = Board("greenhouse", "kestrel")
        main.process_board(c, board, HostLimiter(0.0), CFG, FLAGS, NOW, "t", list_board=lambda b, lim: (503, []),
                           detail=lambda *a: (404, None), post=pushes)
        later = NOW + timedelta(minutes=5)
        main.process_board(c, board, HostLimiter(0.0), CFG, FLAGS, later, "t",
                           list_board=lambda b, lim: (200, [reach_posting(NOW - timedelta(days=10))]),
                           detail=lambda *a: (404, None), post=pushes)
        self.assertEqual(pushes.sent, [])
        self.assertEqual(c.execute("SELECT backlog FROM postings").fetchone()[0], 1)


def gh_fresh(job_id="5"):
    return Posting(ats="greenhouse", board="acmegh", job_id=job_id, title="Implementation Engineer", url="https://x/5",
                   location="Remote - US", workplace="", published=NOW - timedelta(hours=1), comp=[], text=None, company="Acme GH")


class DetailRetryTest(unittest.TestCase):
    def setUp(self):
        _, self.c = fresh_db()
        self.board = Board("greenhouse", "acmegh")
        watchlist.record_poll(self.c, self.board, 200, NOW - timedelta(hours=1))
        watchlist.mark_ok(self.c, self.board, NOW - timedelta(hours=1))

    def run_once(self, detail, now):
        return main.process_board(self.c, self.board, HostLimiter(0.0), CFG, FLAGS, now, None,
                                  list_board=lambda b, lim: (200, [gh_fresh()]), detail=detail, post=Pushes())

    def full(self, b, jid, lim):
        p = gh_fresh(jid)
        p.text = "Build integrations. Pay: $120K - $150K. 3+ years of experience."
        return 200, p

    def test_failed_detail_retries_next_cycle(self):
        self.run_once(lambda *a: (404, None), NOW)
        self.assertFalse(db.is_known(self.c, gh_fresh().key))
        self.run_once(self.full, NOW + timedelta(minutes=5))
        row = self.c.execute("SELECT keep, reason FROM decisions").fetchone()
        self.assertEqual((row["keep"], row["reason"]), (1, ""))

    def test_detail_gives_up_after_three(self):
        for i in range(3):
            self.run_once(lambda *a: (404, None), NOW + timedelta(minutes=5 * i))
        row = self.c.execute("SELECT keep, reason FROM decisions").fetchone()
        self.assertEqual((row["keep"], row["reason"]), (0, "no_detail"))

    def test_a_rate_limited_detail_is_not_charged_to_the_posting(self):
        # A 429, 403, 5xx or network error is the host's trouble: the posting stays unknown and keeps all its tries,
        # and the poll ends as a host error so the worker backs the host off.
        for i in range(3):
            out = self.run_once(lambda *a: (429, None), NOW + timedelta(minutes=5 * i))
            self.assertEqual(out["status"], 429)
        self.assertFalse(db.is_known(self.c, gh_fresh().key))
        self.assertIsNone(self.c.execute("SELECT 1 FROM detail_failures").fetchone())
        self.run_once(self.full, NOW + timedelta(minutes=15))
        row = self.c.execute("SELECT keep, reason FROM decisions").fetchone()
        self.assertEqual((row["keep"], row["reason"]), (1, ""))

    def test_a_host_failure_stops_detail_fetches_for_the_rest_of_the_poll(self):
        known = gh_fresh("9")
        main.process_board(self.c, self.board, HostLimiter(0.0), CFG, FLAGS, NOW, None,
                           list_board=lambda b, lim: (200, [known]), detail=self.full, post=Pushes())
        calls = []

        def down(b, jid, lim):
            calls.append(jid)
            return 503, None

        a, b = gh_fresh("1"), gh_fresh("2")
        b.title = "Implementation Engineer, Billing"  # a lane title, so it needs its description too
        out = main.process_board(self.c, self.board, HostLimiter(0.0), CFG, FLAGS, NOW + timedelta(minutes=5), None,
                                 list_board=lambda _b, lim: (200, [a, b, known]), detail=down, post=Pushes())
        self.assertEqual((out["status"], calls), (503, ["1"]))
        self.assertEqual([db.is_known(self.c, x.key) for x in (a, b)], [False, False])  # both tried next poll
        self.assertIsNone(self.c.execute("SELECT closed_at FROM postings WHERE key = ?", (known.key,)).fetchone()[0])

    def test_a_detail_host_failure_makes_the_worker_back_off(self):
        self.c.execute("UPDATE boards SET active = 1, seed_last_match = '2026-11-19' WHERE slug = 'acmegh'")
        self.c.commit()
        r = main.worker_step(self.c, "greenhouse", NOW + timedelta(minutes=10), cfg=CFG, flags=FLAGS, limiter=HostLimiter(0.0),
                             queue={}, topic=None, list_board=lambda b, lim: (200, [gh_fresh()]),
                             detail=lambda *a: (429, None), post=Pushes())
        self.assertEqual(r, "host_error")
        self.assertEqual(self.c.execute("SELECT fail_count FROM boards WHERE slug = 'acmegh'").fetchone()[0], 0)

    def test_reach_postings_skip_detail(self):
        def boom(*a):
            raise AssertionError("reach rules don't need the description")
        pushes = Pushes()
        main.process_board(self.c, Board("greenhouse", "kestrel"), HostLimiter(0.0), CFG, FLAGS, NOW, "t",
                           list_board=lambda b, lim: (200, [reach_posting(NOW - timedelta(hours=1))]), detail=boom, post=pushes)
        self.assertEqual(len(pushes.sent), 1)


def gh_backlog(job_id, title="Implementation Engineer"):
    p = gh_fresh(job_id)
    p.title, p.published = title, NOW - timedelta(days=2, hours=12)  # backlog (over 48 hours) and within the 3-day age
    return p


GH_TEAMS = ["Payments", "Billing", "Identity", "Search", "Mobile", "Growth", "Platform", "Data", "Risk", "Core", "Ads",
            "Maps", "Voice", "Chat"]


class DrainTest(unittest.TestCase):
    """Kept backlog postings (open before a board's first poll) are judged again on a later poll and, if still kept,
    released to the tailor queue."""

    def setUp(self):
        _, self.c = fresh_db()
        self.board = Board("ashby", "acme")

    def poll(self, posts, now, flags=FLAGS, detail=None, board=None):
        return main.process_board(self.c, board or self.board, HostLimiter(0.0), CFG, flags, now, None,
                                  list_board=lambda b, lim: (200, list(posts)), detail=detail or (lambda *a: (404, None)),
                                  post=Pushes())

    def released(self):
        return {r["key"]: (r["kept"], r["reason"]) for r in self.c.execute("SELECT key, kept, reason FROM released")}

    def eligible(self, now):
        return [r["key"] for r in tailor_queue._eligible(self.c, now, CFG)]

    def test_kept_backlog_posting_releases_on_the_next_poll(self):
        p = kept_posting("1", published=NOW - timedelta(days=2, hours=12))
        self.poll([p], NOW)  # the board's first poll: open over 48 hours, so backlog, and still within the 3-day age
        self.assertEqual(self.c.execute("SELECT keep FROM decisions").fetchone()[0], 1)
        self.assertEqual(self.eligible(NOW), [])
        self.poll([p], NOW + timedelta(minutes=30))
        self.assertEqual(self.released(), {p.key: (1, "")})
        self.assertEqual(self.eligible(NOW + timedelta(minutes=31)), [p.key])
        # decided_at stays, so the drain doesn't count as the day's new decisions
        self.assertEqual(self.c.execute("SELECT decided_at FROM decisions").fetchone()[0], db.iso(NOW))

    def test_backlog_past_the_age_is_not_judged_again(self):
        # Applied only within the posting age (small_max_age_days at a small company like this one), so judging (and
        # fetching) older backlog is wasted work.
        p = kept_posting("1", published=NOW - timedelta(days=CFG.small_max_age_days + 1))
        self.poll([p], NOW)
        self.poll([p], NOW + timedelta(minutes=30))
        self.assertEqual(self.released(), {})

    def test_backlog_that_judges_to_a_drop_now_stays_out(self):
        p = kept_posting("1", published=NOW - timedelta(days=2, hours=12))
        self.poll([p], NOW)
        db.record_application(self.c, kept_posting("9"), NOW, "submitted", None)
        db.record_application(self.c, kept_posting("8"), NOW, "submitted", None)  # two sends: the company is full now
        self.poll([p], NOW + timedelta(minutes=30))
        self.assertEqual(self.released(), {p.key: (0, "cooldown")})
        row = self.c.execute("SELECT keep, reason FROM decisions").fetchone()
        self.assertEqual((row["keep"], row["reason"]), (0, "cooldown"))
        self.assertIsNone(self.c.execute("SELECT 1 FROM posting_text").fetchone())
        self.assertEqual(self.eligible(NOW + timedelta(minutes=31)), [])

    def test_one_send_to_the_company_leaves_a_slot_for_a_fresh_or_backlog_job(self):
        db.record_application(self.c, kept_posting("9"), NOW - timedelta(days=5), "submitted", None)
        b = kept_posting("1", published=NOW - timedelta(days=2, hours=12))
        self.poll([b], NOW)  # first poll: backlog
        watchlist.record_poll(self.c, self.board, 200, NOW)
        f = kept_posting("2", published=NOW + timedelta(minutes=20))
        f.text = "Run customer onboarding projects. 2+ years of experience."  # another role, not a duplicate of b
        self.poll([b, f], NOW + timedelta(minutes=30))
        self.assertEqual(self.released(), {b.key: (1, "")})
        keep = {r["key"]: (r["keep"], r["reason"]) for r in self.c.execute("SELECT key, keep, reason FROM decisions")}
        self.assertEqual(keep, {b.key: (1, ""), f.key: (1, "")})

    def test_fresh_kept_posting_is_not_judged_again(self):
        watchlist.record_poll(self.c, self.board, 200, NOW - timedelta(hours=1))
        watchlist.mark_ok(self.c, self.board, NOW - timedelta(hours=1))
        p = kept_posting("1")
        self.poll([p], NOW)
        with mock.patch.object(main, "evaluate", side_effect=AssertionError("judged again")):
            self.poll([p], NOW + timedelta(minutes=30))
        self.assertEqual(self.released(), {})
        self.assertEqual(self.eligible(NOW + timedelta(minutes=31)), [p.key])

    def test_reach_backlog_never_releases(self):
        board = Board("greenhouse", "kestrel")
        r = reach_posting(NOW - timedelta(days=10))
        self.poll([r], NOW, board=board)
        self.poll([r], NOW + timedelta(minutes=30), board=board)
        self.assertEqual(self.released(), {})

    def gh_first_poll(self, n):
        posts = [gh_backlog(str(i), f"Implementation Engineer, {GH_TEAMS[i]}") for i in range(n)]
        floor = MasterFlags(False, 120000)  # with a floor, a posting that lists no pay can be kept
        self.poll(posts, NOW, flags=floor, board=Board("greenhouse", "acmegh"))
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM decisions WHERE keep = 1").fetchone()[0], n)
        return posts, floor

    def test_greenhouse_backlog_fetches_the_description_a_few_per_poll(self):
        posts, floor = self.gh_first_poll(main.DRAIN_DETAILS + 2)
        calls = []

        def detail(b, jid, lim):
            calls.append(jid)
            full = gh_backlog(jid, next(p.title for p in posts if p.job_id == jid))
            full.text = "Build integrations. 3+ years of experience."
            return 200, full

        board = Board("greenhouse", "acmegh")
        self.poll(posts, NOW + timedelta(minutes=30), flags=floor, detail=detail, board=board)
        self.assertEqual((len(calls), len(self.released())), (main.DRAIN_DETAILS, main.DRAIN_DETAILS))
        self.poll(posts, NOW + timedelta(minutes=60), flags=floor, detail=detail, board=board)
        self.assertEqual(len(self.released()), main.DRAIN_DETAILS + 2)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM posting_text").fetchone()[0], main.DRAIN_DETAILS + 2)

    def test_no_pay_drops_are_judged_again_once_a_floor_is_set(self):
        watchlist.record_poll(self.c, self.board, 200, NOW - timedelta(hours=1))
        watchlist.mark_ok(self.c, self.board, NOW - timedelta(hours=1))
        p = kept_posting("1")
        p.comp, p.text = [], "Build integrations. Competitive pay. 3+ years of experience."
        self.poll([p], NOW)
        self.poll([p], NOW + timedelta(minutes=30))  # no floor yet: not judged again, so not used up
        self.assertEqual((self.released(), self.c.execute("SELECT reason FROM decisions").fetchone()[0]), ({}, "no_salary"))
        floor = MasterFlags(False, 130000)
        self.poll([p], NOW + timedelta(minutes=60), flags=floor)
        self.assertEqual(self.released(), {p.key: (1, "")})
        self.assertEqual(self.eligible(NOW + timedelta(minutes=61)), [p.key])
        with mock.patch.object(main, "evaluate", side_effect=AssertionError("judged again")):
            self.poll([p], NOW + timedelta(minutes=90), flags=floor)  # once only

    def test_greenhouse_no_pay_backlog_fetches_its_description_once_a_floor_is_set(self):
        board = Board("greenhouse", "acmegh")
        p = gh_backlog("1")
        self.poll([p], NOW, board=board)
        self.assertEqual(self.c.execute("SELECT reason FROM decisions").fetchone()[0], "no_salary")
        full = gh_backlog("1")
        full.text = "Build integrations. 3+ years of experience."
        self.poll([p], NOW + timedelta(minutes=30), flags=MasterFlags(False, 130000), board=board, detail=lambda *a: (200, full))
        self.assertEqual(self.released(), {p.key: (1, "")})

    def test_greenhouse_drain_gives_up_after_three_failed_fetches(self):
        posts, floor = self.gh_first_poll(1)
        for i in range(1, 4):
            self.poll(posts, NOW + timedelta(minutes=30 * i), flags=floor, board=Board("greenhouse", "acmegh"))
        self.assertEqual(self.released(), {posts[0].key: (0, "no_detail")})
        self.assertEqual(self.c.execute("SELECT keep, reason FROM decisions").fetchone()[:], (0, "no_detail"))

    def test_greenhouse_drain_host_failure_is_not_charged(self):
        posts, floor = self.gh_first_poll(1)
        board = Board("greenhouse", "acmegh")
        for i in range(1, 4):
            out = self.poll(posts, NOW + timedelta(minutes=30 * i), flags=floor, board=board, detail=lambda *a: (503, None))
            self.assertEqual(out["status"], 503)
        self.assertEqual(self.released(), {})
        self.assertIsNone(self.c.execute("SELECT 1 FROM detail_failures").fetchone())
        full = gh_backlog("0", posts[0].title)
        full.text = "Build integrations. 3+ years of experience."
        self.poll(posts, NOW + timedelta(minutes=150), flags=floor, board=board, detail=lambda *a: (200, full))
        self.assertEqual(self.released(), {posts[0].key: (1, "")})


class WorkerTest(unittest.TestCase):
    def test_host_error_reported(self):
        _, c = fresh_db()
        c.execute("INSERT INTO boards (ats, slug, active, seed_last_match, added_at) VALUES ('ashby','x',1,'2026-11-19',?)",
                  (NOW.isoformat(),))
        c.commit()
        r = main.worker_step(c, "ashby", NOW, cfg=CFG, flags=FLAGS, limiter=HostLimiter(0.0), queue={}, topic=None,
                             list_board=lambda b, lim: (503, []), detail=lambda *a: (404, None), post=Pushes())
        self.assertEqual(r, "host_error")

    def test_worker_survives_exception(self):
        _, c = fresh_db()
        for slug in ("boom", "fine"):
            c.execute("INSERT INTO boards (ats, slug, active, seed_last_match, added_at) VALUES ('ashby', ?, 1, '2026-11-19', ?)",
                      (slug, NOW.isoformat()))
        c.commit()

        def lister(b, lim):
            if b.slug == "boom":
                raise RuntimeError("bad json")
            return 200, []

        kw = dict(cfg=CFG, flags=FLAGS, limiter=HostLimiter(0.0), queue={}, topic=None, list_board=lister,
                  detail=lambda *a: (404, None), post=Pushes())
        with self.assertLogs("watcher", level="ERROR"):
            results = [main.worker_step(c, "ashby", NOW, **kw), main.worker_step(c, "ashby", NOW, **kw)]
        self.assertEqual(sorted(results), ["error", "poll"])
        self.assertEqual(main.worker_step(c, "ashby", NOW, **kw), "idle")

    def test_lock_error_is_not_charged_to_the_board(self):
        # Another thread holding the write lock past the busy timeout is no fault of the board: three of those must not
        # back a healthy board off to daily polling.
        _, c = fresh_db()
        c.execute("INSERT INTO boards (ats, slug, active, seed_last_match, added_at) VALUES ('ashby','acme',1,'2026-11-19',?)",
                  (NOW.isoformat(),))
        c.commit()
        kw = dict(cfg=CFG, flags=FLAGS, limiter=HostLimiter(0.0), queue={}, topic=None,
                  list_board=lambda b, lim: (200, [kept_posting()]), detail=lambda *a: (200, None), post=Pushes())
        locked = sqlite3.OperationalError("database is locked")
        with mock.patch.object(db, "upsert_posting", side_effect=locked), self.assertLogs("watcher", level="WARNING"):
            results = [main.worker_step(c, "ashby", NOW + timedelta(minutes=10 * i), **kw) for i in range(3)]
        self.assertEqual(results, ["error"] * 3)
        self.assertEqual(c.execute("SELECT fail_count FROM boards WHERE slug = 'acme'").fetchone()[0], 0)

    def test_a_lock_on_the_failure_write_does_not_raise(self):
        # The except path's own write can hit the same lock; it must not escape and kill the poller thread.
        path, c = fresh_db()
        c.execute("INSERT INTO boards (ats, slug, active, seed_last_match, added_at) VALUES ('ashby','acme',1,'2026-11-19',?)",
                  (NOW.isoformat(),))
        c.commit()
        mine = sqlite3.connect(str(path), timeout=0.05)
        mine.row_factory = sqlite3.Row
        other = db.connect(path)
        other.execute("BEGIN IMMEDIATE")  # another thread's long write holds the lock
        try:
            with self.assertLogs("watcher", level="WARNING"):
                r = main.worker_step(mine, "ashby", NOW, cfg=CFG, flags=FLAGS, limiter=HostLimiter(0.0), queue={}, topic=None,
                                     list_board=lambda b, lim: (200, [kept_posting()]), detail=lambda *a: (200, None),
                                     post=Pushes())
        except sqlite3.OperationalError:
            self.fail("a lock error escaped worker_step")
        finally:
            other.rollback()
        self.assertEqual(r, "error")
        self.assertFalse(mine.in_transaction)  # rolled back, so the next step starts clean
        self.assertEqual(tuple(mine.execute("SELECT fail_count, last_status FROM boards WHERE slug = 'acme'").fetchone()),
                         (0, None))

    def test_the_worker_thread_survives_a_failing_step(self):
        path, _ = fresh_db()

        class Stop(threading.Event):
            def wait(self, timeout=None):  # no real sleeps in the test
                return self.is_set()

        stop, calls = Stop(), []

        def step(*a, **kw):
            calls.append(1)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")  # say, from next_work, outside worker_step's try
            stop.set()
            return "idle"

        heartbeat = {}
        with mock.patch.object(main, "worker_step", side_effect=step), self.assertLogs("watcher", level="ERROR"):
            try:
                main._worker("ashby", dataclasses.replace(CFG, db_path=path), HostLimiter(0.0), {}, heartbeat, stop)
            except sqlite3.OperationalError:
                self.fail("the worker thread died")
        self.assertEqual(len(calls), 2)
        self.assertIn("ashby", heartbeat)

    def test_sweep_records_what_the_board_answered(self):
        _, c = fresh_db()
        queue = {"ashby": deque([Board("ashby", "gone"), Board("ashby", "busy"), Board("ashby", "boom")])}

        def lister(b, lim):
            if b.slug == "boom":
                raise RuntimeError("bad json")
            return {"gone": (404, []), "busy": (503, [])}[b.slug]

        kw = dict(cfg=CFG, flags=FLAGS, limiter=HostLimiter(0.0), queue=queue, topic=None, list_board=lister,
                  detail=lambda *a: (404, None), post=Pushes())
        self.assertEqual(main.worker_step(c, "ashby", NOW, **kw), "sweep")
        self.assertEqual(main.worker_step(c, "ashby", NOW, **kw), "host_error")
        with self.assertLogs("watcher", level="ERROR"):
            self.assertEqual(main.worker_step(c, "ashby", NOW, **kw), "error")
        self.assertEqual({r["slug"]: r["status"] for r in c.execute("SELECT slug, status FROM sweeps")},
                         {"gone": 404, "boom": -2})  # the 503 isn't the board's fault, so it is swept again first

    def test_a_sweep_that_promotes_says_so(self):
        _, c = fresh_db()
        post = Posting(ats="ashby", board="newco", job_id="1", title="Implementation Engineer", url="u",
                       location="Remote - US", workplace="Remote", published=NOW, comp=[], text="", company="newco")
        main.worker_step(c, "ashby", NOW, cfg=CFG, flags=FLAGS, limiter=HostLimiter(0.0),
                         queue={"ashby": deque([Board("ashby", "newco")])}, topic=None,
                         list_board=lambda b, lim: (200, [post]), detail=lambda *a: (404, None), post=Pushes())
        self.assertEqual(tuple(c.execute("SELECT status, promoted FROM sweeps WHERE slug = 'newco'").fetchone()), (200, 1))
        self.assertEqual(c.execute("SELECT active FROM boards WHERE slug = 'newco'").fetchone()[0], 1)

    def test_the_sweep_queue_is_rebuilt_from_what_was_swept(self):
        _, c = fresh_db()
        watchlist.record_sweep(c, Board("ashby", "a"), 200, NOW - timedelta(hours=1))
        queue = {"ashby": deque([Board("ashby", "left-over")])}
        n = main.queue_sweep(c, queue, NOW, [Board("ashby", "a"), Board("ashby", "b"), Board("lever", "c")])
        self.assertEqual(n, 2)
        self.assertEqual({k: list(v) for k, v in queue.items()},
                         {"greenhouse": [], "ashby": [Board("ashby", "b")], "lever": [Board("lever", "c")], "workable": []})


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.path, c = fresh_db()
        watchlist.seed_active(c, now=NOW)
        self.srv = make_server(str(self.path), "secret-token", 0)
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def get(self, path, token=None):
        req = urllib.request.Request(self.base + path, headers={"Authorization": f"Bearer {token}"} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_health_ok(self):
        self.assertEqual(self.get("/health"), (200, "ok"))

    def test_privacy_page_needs_no_token(self):
        for path in ("/", "/privacy"):
            status, body = self.get(path)
            self.assertEqual(status, 200)
            self.assertIn("gmail.send", body)
            self.assertNotIn("@", body)

    def test_status_requires_token(self):
        self.assertEqual(self.get("/v1/status")[0], 401)
        self.assertEqual(self.get("/v1/status", "wrong")[0], 401)
        status, body = self.get("/v1/status", "secret-token")
        self.assertEqual(status, 200)
        d = json.loads(body)
        self.assertEqual(d["boards_active"], 1055)
        for k in ("boards_priority", "boards_backed_off", "postings_today", "kept_today", "alerts_today", "last_cycle_at"):
            self.assertIn(k, d)
        self.assertEqual(self.get("/nope", "secret-token")[0], 404)


class StatusCountTest(unittest.TestCase):
    def test_status_counts(self):
        from watcher.api import status
        _, c = fresh_db()
        now = NOW
        for i, (state, fit) in enumerate([("done", 63), ("done", 30), ("stopped", None), ("queued", None), ("queued", None),
                                                   ("failed", None)]):
            c.execute("INSERT INTO tailor_jobs (key, slug, state, fit, verdict, updated_at) VALUES (?, ?, ?, ?, 'apply', ?)",
                      (f"k{i}", f"k{i}", state, fit, db.iso(now - timedelta(hours=1))))
        c.execute("INSERT INTO batches (id, created_at, fired_at, state, size) VALUES ('b1', ?, ?, 'fired', 2)",
                  (db.iso(now), db.iso(now)))
        c.commit()
        d = status(c, now)
        self.assertEqual((d["tailored_today"], d["would_apply_today"], d["queue_depth"], d["batch_in_flight"]), (3, 1, 2, "b1"))
        self.assertEqual(d["failed_today"], 1)

    def test_status_shows_each_host_and_the_sweep(self):
        from watcher.api import status
        _, c = fresh_db()
        c.execute("INSERT INTO boards (ats, slug, active, seed_last_match, added_at) VALUES ('lever', 'x', 1, ?, ?)",
                  (db.iso(NOW - timedelta(days=1)), db.iso(NOW)))
        c.commit()
        d = status(c, NOW)
        self.assertEqual(d["boards_by_host"]["lever"], {"active": 1, "priority": 1, "rest": 0, "rest_every_s": CFG.poll_rest_s})
        self.assertEqual(set(d["sweep"]), {"greenhouse", "ashby", "lever", "workable"})
        self.assertEqual(d["sweep"]["lever"]["pool"], sum(b.ats == "lever" for b in watchlist.load_pool()))

    def test_status_funnel_splits_new_from_backlog_and_counts_drop_reasons(self):
        from watcher.api import status
        _, c = fresh_db()
        rows = [("n1", 0, 1, "", "A"), ("n2", 0, 0, "no_lane", None), ("n3", 0, 0, "no_lane", None),
                ("n4", 0, 0, "location", "A"), ("n5", 0, 0, "reach_skip", None), ("b1", 1, 1, "", "D"),
                ("b2", 1, 0, "no_lane", None), ("old", 0, 0, "level", "C")]
        for key, backlog, keep, reason, lane in rows:
            at = db.iso(NOW - timedelta(days=3 if key == "old" else 0, hours=1))
            c.execute("INSERT INTO postings (key, first_seen, backlog) VALUES (?, ?, ?)", (key, at, backlog))
            c.execute("INSERT INTO decisions (key, decided_at, keep, reason, lane, alert) VALUES (?, ?, ?, ?, ?, 0)",
                      (key, at, keep, reason, lane))
        c.commit()
        f = status(c, NOW)["funnel_today"]
        self.assertEqual((f["new"], f["kept_new"], f["backlog"], f["kept_backlog"]), (5, 1, 2, 1))
        self.assertEqual(f["drops"], {"no_lane": 2, "location": 1})
        self.assertEqual(list(f["drops"]), ["no_lane", "location"])
        self.assertEqual(f["kept_by_lane"], {"A": 1})

    def test_funnel_breaks_down_location_level_near_titles_and_open_backlog(self):
        from watcher.api import status
        _, c = fresh_db()
        at = db.iso(NOW - timedelta(hours=1))
        rows = [("l1", "Implementation Engineer", "Austin, TX", "", "location", 0, 0, None),
                ("l2", "Implementation Engineer", "Austin, Texas", "", "location", 0, 0, None),
                ("l3", "Solutions Engineer", "London, UK", "", "location", 0, 0, None),
                ("l4", "Solutions Engineer", "Denver, CO", "", "location", 0, 0, None),
                ("v1", "Staff Analytics Engineer", "Remote", "Remote", "level", 0, 0, None),
                ("v2", "Senior Analytics Engineer", "Remote", "Remote", "level", 0, 0, None),
                ("n1", "Technical Program Manager", "Remote", "Remote", "no_lane", 0, 0, None),
                ("n2", "Technical Program Manager", "Remote", "Remote", "no_lane", 0, 0, None),
                ("n3", "Account Executive", "Remote", "Remote", "no_lane", 0, 0, None),
                ("b1", "Implementation Engineer", "Remote", "Remote", "", 1, 1, None),
                ("b2", "Implementation Engineer", "Remote", "Remote", "", 1, 1, at)]
        for key, title, loc, wp, reason, backlog, keep, closed in rows:
            first = db.iso(NOW - timedelta(days=20)) if backlog else at
            c.execute("INSERT INTO postings (key, title, location, workplace, first_seen, backlog, closed_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)", (key, title, loc, wp, first, backlog, closed))
            c.execute("INSERT INTO decisions (key, decided_at, keep, reason, lane, alert) VALUES (?, ?, ?, ?, 'A', 0)",
                      (key, first, keep, reason))
        c.commit()
        f = status(c, NOW)["funnel_today"]
        self.assertEqual(f["location_drops"], {"austin": 2, "other_us": 1, "outside_us": 1})
        self.assertEqual(f["level_drops"], {"senior": 1, "staff+": 1})
        self.assertEqual(f["near_titles"], {"technical program manager": 2})
        self.assertEqual(f["open_backlog_kept"], 1)

    def test_funnel_reports_the_backlog_drain_and_the_pool_left_to_judge_again(self):
        from watcher.api import status
        _, c = fresh_db()
        old, today, yesterday = NOW - timedelta(days=20), NOW - timedelta(hours=1), NOW - timedelta(days=2)
        rows = [  # key, ats, location, backlog, keep, reason, released (at, kept, reason)
            ("w1", "ashby", "Remote", 1, 1, "", None),
            ("w2", "lever", "Remote", 1, 1, "", None),
            ("r1", "ashby", "Remote", 1, 1, "", (today, 1, "")),
            ("r2", "ashby", "Remote", 1, 0, "ghost_score", (today, 0, "ghost_score")),
            ("r3", "ashby", "Remote", 1, 1, "", (yesterday, 1, "")),
            ("g1", "greenhouse", "Remote", 1, 0, "no_salary", None),
            ("g2", "greenhouse", "Remote", 0, 0, "no_salary", None),
            ("l1", "ashby", "San Francisco, CA", 0, 0, "location", None),
            ("l2", "ashby", "London, UK", 0, 0, "location", None)]
        for key, ats, loc, backlog, keep, reason, rel in rows:
            c.execute("INSERT INTO postings (key, ats, title, location, workplace, first_seen, backlog) "
                      "VALUES (?, ?, 'Implementation Engineer', ?, '', ?, ?)", (key, ats, loc, db.iso(old), backlog))
            c.execute("INSERT INTO decisions (key, decided_at, keep, reason, lane, alert) VALUES (?, ?, ?, ?, 'A', 0)",
                      (key, db.iso(old), keep, reason))
            if rel:
                c.execute("INSERT INTO released (key, at, kept, reason) VALUES (?, ?, ?, ?)", (key, db.iso(rel[0]), *rel[1:]))
        c.execute("INSERT INTO tailor_jobs (key, slug, state, queued_at) VALUES ('r3', 'r3', 'done', ?)", (db.iso(today),))
        c.commit()
        f = status(c, NOW)["funnel_today"]
        self.assertEqual((f["open_backlog_kept"], f["open_backlog_kept_by_ats"]), (2, {"ashby": 1, "lever": 1}))
        self.assertEqual(f["drain"], {"released_today": 2, "kept_today": 1, "dropped_today": {"ghost_score": 1},
                                      "released_not_queued": 1, "not_queued_why": {"no_text": 1},
                                      "backlog_queued_today": 1})
        self.assertEqual(f["judge_again_pool"], {"greenhouse_backlog_no_salary": 1, "location_now_enabled": 1})

    def test_funnel_says_why_released_backlog_is_not_queued(self):
        from watcher.api import status
        _, c = fresh_db()
        old, today = NOW - timedelta(days=20), NOW - timedelta(hours=1)
        rows = [  # key, company, keep, reason, has text
            ("q1", "recheckco", 0, "recheck:years", True),
            ("q2", "notextco", 1, "", False),
            ("q3", "coolco", 1, "", True),
            ("q4", "busyco", 1, "", True),
            ("q5", "freeco", 1, "", True),
            ("q6", "busyco", 1, "", True),  # q6 and q7 are busyco's two jobs in flight, not released
            ("q7", "busyco", 1, "", True),
            ("q8", "halfco", 1, "", True)]  # one send in the window leaves halfco a slot
        for key, company, keep, reason, text in rows:
            c.execute("INSERT INTO postings (key, ats, company, company_key, title, location, workplace, first_seen, "
                      "backlog) VALUES (?, 'ashby', ?, ?, 'Implementation Engineer', 'Remote', '', ?, 1)",
                      (key, company, company, db.iso(old)))
            c.execute("INSERT INTO decisions (key, decided_at, keep, reason, lane, alert) VALUES (?, ?, ?, ?, 'A', 0)",
                      (key, db.iso(old), keep, reason))
            if text:
                db.store_text(c, key, "text", [], old)
            if key not in ("q6", "q7"):
                c.execute("INSERT INTO released (key, at, kept, reason) VALUES (?, ?, 1, '')", (key, db.iso(today)))
        for key in ("q6", "q7"):
            c.execute("INSERT INTO tailor_jobs (key, slug, state, queued_at) VALUES (?, ?, 'queued', ?)",
                      (key, key, db.iso(today)))
        for key, company in (("x1", "coolco"), ("x2", "coolco"), ("x3", "halfco")):
            c.execute("INSERT INTO applications (key, company_key, submitted_at, status) VALUES (?, ?, ?, 'sent')",
                      (key, company, db.iso(NOW - timedelta(days=3))))
        c.commit()
        d = status(c, NOW)["funnel_today"]["drain"]
        self.assertEqual(d["released_not_queued"], 6)
        self.assertEqual(d["not_queued_why"], {"ready": 2, "dropped_on_recheck": 1, "no_text": 1, "company_cooldown": 1,
                                               "same_company_in_flight": 1})

    def test_status_submit_fields(self):
        from watcher.api import status
        from watcher import tsenta_auth
        _, c = fresh_db()
        c.execute("INSERT INTO submissions (key, state, mode, submitted_at) VALUES ('k1', 'submitted', 'live', ?)",
                  (db.iso(NOW - timedelta(hours=1)),))
        c.commit()
        d = status(c, NOW, env={"SUBMIT_ENABLED": "1"})
        self.assertEqual((d["submit_mode"], d["submitted_today"], d["submit_paused"]), ("live", 1, None))
        tsenta_auth.set_pause(c, "quota")
        self.assertEqual(status(c, NOW, env={})["submit_mode"], "off")
        self.assertEqual(status(c, NOW, env={})["submit_paused"], "quota")

    def test_status_counts_dry_runs_failures_and_skips(self):
        from watcher.api import status
        _, c = fresh_db()
        recent, old = db.iso(NOW - timedelta(hours=2)), db.iso(NOW - timedelta(hours=30))
        for key, state, mode, reason, at in [("a", "dry_run", "dry_run", None, recent), ("b", "dry_run", "dry_run", None, old),
                                             ("c", "failed", "dry_run", None, recent), ("d", "skipped", "dry_run", "reach", recent),
                                             ("e", "skipped", "dry_run", "cooldown", recent),
                                             ("f", "skipped", "dry_run", "cooldown", recent)]:
            c.execute("INSERT INTO submissions (key, state, mode, reason, decided_at) VALUES (?, ?, ?, ?, ?)",
                      (key, state, mode, reason, at))
        c.commit()
        d = status(c, NOW, env={"SUBMIT_DRY_RUN": "1"})
        self.assertEqual((d["dry_run_today"], d["submit_failed_today"]), (1, 1))
        self.assertEqual(d["submit_skips_today"], {"cooldown": 2, "reach": 1})

    def test_status_lists_backed_off_boards(self):
        from watcher.api import status
        _, c = fresh_db()
        with self.assertLogs("watcher", level="WARNING"):
            for i in range(3):
                watchlist.record_poll(c, Board("lever", "gone"), 404, NOW)
        self.assertEqual(status(c, NOW)["backed_off"], ["lever/gone"])

    def test_alerts_today_counts_only_sent_alerts(self):
        from watcher.api import status
        _, c = fresh_db()
        backlog = reach_posting(NOW - timedelta(days=10))
        main.process_board(c, Board("greenhouse", "kestrel"), HostLimiter(0.0), CFG, FLAGS, NOW, None,
                           list_board=lambda b, lim: (200, [backlog]), detail=lambda *a: (404, None), post=Pushes())
        self.assertEqual(status(c, NOW)["alerts_today"], 0)
        db.claim_once(c, "reach", "greenhouse:kestrel:99", NOW)
        self.assertEqual(status(c, NOW)["alerts_today"], 1)


if __name__ == "__main__":
    unittest.main()
