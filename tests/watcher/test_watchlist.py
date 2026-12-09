import csv
import tempfile
import unittest
from collections import deque
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from watcher import db, watchlist
from watcher.config import load_config
from watcher.master import MasterFlags
from watcher.models import Board, Decision, Posting

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
CFG = load_config(env={})
FLAGS = MasterFlags(False, None)


def fresh():
    c = db.connect(":memory:")
    db.init_schema(c)
    return c


def seed_file(rows):
    p = Path(tempfile.mkdtemp()) / "active.csv"
    with p.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ats", "slug", "matches", "last_match_published"])
        w.writerows(rows)
    return p


class WatchlistTest(unittest.TestCase):
    def test_load_pool(self):
        pool = watchlist.load_pool((watchlist.POOL,))
        self.assertEqual(len(pool), 1200)
        self.assertIsInstance(pool[0], Board)

    def test_pool_reads_every_file_once(self):
        pool = watchlist.load_pool()
        self.assertEqual(len(pool), len(set(pool)))
        self.assertEqual({b.ats for b in pool}, {"greenhouse", "ashby", "lever", "workable"})
        self.assertEqual(pool[:3], watchlist.load_pool((watchlist.POOL,))[:3])

    def test_pool_skips_headers_and_repeats(self):
        d = Path(tempfile.mkdtemp())
        (d / "a.csv").write_text("ashby,one\ngreenhouse,two\n")
        (d / "b.csv").write_text("ats,slug,company,source\nashby,one,,x\nlever, three ,,x\nlever,,,x\n")
        self.assertEqual(watchlist.load_pool((d / "a.csv", d / "b.csv")),
                         [Board("ashby", "one"), Board("greenhouse", "two"), Board("lever", "three")])

    def test_seed_active_once(self):
        c = fresh()
        path = watchlist.ACTIVE_SEED
        self.assertEqual(watchlist.seed_active(c, path), 1055)
        self.assertEqual(watchlist.seed_active(c, path), 0)

    def test_tiers_cap_and_order(self):
        c = fresh()
        watchlist.seed_active(c, seed_file([
            ["greenhouse", "a", 1, "2026-11-18"], ["greenhouse", "b", 1, "2026-11-10"],
            ["greenhouse", "c", 1, "2026-11-15"], ["greenhouse", "old", 1, "2026-10-10"]]))
        pri, rest = watchlist.tiers(c, NOW, cap_per_host=2)
        self.assertEqual([b.slug for b in pri], ["a", "c"])
        self.assertEqual(sorted(b.slug for b in rest), ["b", "old"])

    def test_budget_fits(self):
        c = fresh()
        watchlist.seed_active(c, watchlist.ACTIVE_SEED)
        pri, rest = watchlist.tiers(c, NOW, cap_per_host=CFG.priority_cap_per_host)
        for ats in ("greenhouse", "ashby", "lever"):
            with self.subTest(ats=ats):
                n_pri = sum(b.ats == ats for b in pri)
                n_rest = sum(b.ats == ats for b in rest)
                self.assertLessEqual(6 * n_pri + n_rest, 1440)

    def test_due_cadence(self):
        c = fresh()
        b = Board("ashby", "x")
        self.assertTrue(watchlist.due(c, b, "priority", NOW, CFG))
        watchlist.record_poll(c, b, 200, NOW)
        self.assertFalse(watchlist.due(c, b, "priority", NOW + timedelta(seconds=299), CFG))
        self.assertTrue(watchlist.due(c, b, "priority", NOW + timedelta(seconds=300), CFG))
        self.assertFalse(watchlist.due(c, b, "rest", NOW + timedelta(seconds=1200), CFG))
        self.assertTrue(watchlist.due(c, b, "rest", NOW + timedelta(seconds=1800), CFG))

    def test_first_poll_until_a_success(self):
        c = fresh()
        b = Board("ashby", "x")
        self.assertTrue(watchlist.is_first_poll(c, b, NOW))
        watchlist.record_poll(c, b, 503, NOW)
        self.assertTrue(watchlist.is_first_poll(c, b, NOW))
        watchlist.mark_ok(c, b, NOW)
        self.assertFalse(watchlist.is_first_poll(c, b, NOW + timedelta(hours=1)))
        self.assertTrue(watchlist.is_first_poll(c, b, NOW + timedelta(hours=49)))

    def test_transient_failures_dont_back_off(self):
        c = fresh()
        for status in (429, 503, -1, 403):
            b = Board("greenhouse", f"t{status}")
            for i in range(3):
                watchlist.record_poll(c, b, status, NOW)
            with self.subTest(status=status):
                self.assertTrue(watchlist.due(c, b, "priority", NOW + timedelta(seconds=300), CFG))

    def test_board_failures_log_once(self):
        c = fresh()
        b = Board("lever", "gone")
        with self.assertLogs("watcher", level="WARNING") as logs:
            for i in range(4):
                watchlist.record_poll(c, b, 404, NOW + timedelta(minutes=i))
        self.assertEqual(len([m for m in logs.output if "lever/gone" in m]), 1)

    def test_backoff_after_three_failures(self):
        c = fresh()
        b = Board("lever", "gone")
        for i in range(3):
            watchlist.record_poll(c, b, 404, NOW + timedelta(minutes=i))
        self.assertFalse(watchlist.due(c, b, "priority", NOW + timedelta(hours=1), CFG))
        self.assertTrue(watchlist.due(c, b, "priority", NOW + timedelta(hours=25), CFG))
        watchlist.record_poll(c, b, 200, NOW + timedelta(hours=25))
        self.assertTrue(watchlist.due(c, b, "priority", NOW + timedelta(hours=25, seconds=300), CFG))

    def test_sweep_yields_to_due_boards(self):
        c = fresh()
        watchlist.seed_active(c, seed_file([["ashby", "due-one", 1, "2026-11-18"]]))
        queue = watchlist.start_sweep(c, [Board("ashby", "sweep-one")], NOW)
        self.assertEqual(watchlist.next_work(c, "ashby", NOW, CFG, queue), ("poll", Board("ashby", "due-one")))
        watchlist.record_poll(c, Board("ashby", "due-one"), 200, NOW)
        self.assertEqual(watchlist.next_work(c, "ashby", NOW, CFG, queue), ("sweep", Board("ashby", "sweep-one")))
        self.assertIsNone(watchlist.next_work(c, "ashby", NOW, CFG, queue))

    def test_sweep_board_promotes(self):
        c = fresh()
        b = Board("ashby", "newco")
        match = Posting(ats="ashby", board="newco", job_id="1", title="Implementation Engineer", url="u",
                        location="Remote - US", workplace="Remote", published=NOW, comp=[], text="", company="newco")
        miss = Posting(ats="ashby", board="other", job_id="1", title="Office Manager", url="u", location="Remote - US",
                       workplace="Remote", published=NOW, comp=[], text="", company="other")
        self.assertTrue(watchlist.sweep_board(c, b, [match], NOW, CFG, FLAGS))
        self.assertFalse(watchlist.sweep_board(c, Board("ashby", "other"), [miss], NOW, CFG, FLAGS))
        pri, rest = watchlist.tiers(c, NOW)
        self.assertIn(b, pri)
        self.assertNotIn(Board("ashby", "other"), pri + rest)

    def test_tiers_rank_by_publish_not_discovery(self):
        c = fresh()
        watchlist.seed_active(c, seed_file([["ashby", "a", 1, "2026-11-18"], ["ashby", "b", 1, "2026-11-10"]]), now=NOW)
        self.assertEqual([x.slug for x in watchlist.tiers(c, NOW, cap_per_host=1)[0]], ["a"])
        old = Posting(ats="ashby", board="b", job_id="9", title="Implementation Engineer", url="u", location="Remote - US",
                      workplace="Remote", published=datetime(2026, 11, 5, tzinfo=timezone.utc), comp=[], text="", company="b")
        db.upsert_posting(c, old, NOW, first_poll_of_board=True)
        db.save_decision(c, old, Decision(True, "", "A", "remote", 0, 1.0, False), NOW)
        self.assertEqual([x.slug for x in watchlist.tiers(c, NOW, cap_per_host=1)[0]], ["a"])

    def test_sweep_board_stores_newest_published(self):
        c = fresh()
        b = Board("ashby", "newco")
        posts = [Posting(ats="ashby", board="newco", job_id=str(i), title="Implementation Engineer", url="u",
                         location="Remote - US", workplace="Remote", published=d, comp=[], text="", company="newco")
                 for i, d in enumerate([datetime(2026, 10, 1, tzinfo=timezone.utc), datetime(2026, 11, 1, tzinfo=timezone.utc)])]
        watchlist.sweep_board(c, b, posts, NOW, CFG, FLAGS)
        stored = c.execute("SELECT seed_last_match FROM boards WHERE slug='newco'").fetchone()[0]
        self.assertTrue(stored.startswith("2026-11-01"))

    def test_reach_board_pinned(self):
        c = fresh()
        anth = Board("greenhouse", "kestrel")
        watchlist.ensure_reach(c, CFG, NOW)
        pinned = {anth}
        self.assertIn(anth, watchlist.tiers(c, NOW + timedelta(days=90), cap_per_host=0, pinned=pinned)[0])
        self.assertEqual(watchlist.demote_stale(c, NOW + timedelta(days=90), keep=pinned), 0)
        self.assertEqual(watchlist.next_work(c, "greenhouse", NOW, CFG, {}), ("poll", anth))

    def test_demote_stale(self):
        c = fresh()
        watchlist.seed_active(c, seed_file([["ashby", "stale", 1, "2026-09-01"], ["ashby", "fresh", 1, "2026-11-18"]]), now=NOW)
        self.assertEqual(watchlist.demote_stale(c, NOW + timedelta(days=5)), 0)  # seed day counts as a match seen
        later = NOW + timedelta(days=20)
        p = Posting(ats="ashby", board="fresh", job_id="1", title="Implementation Engineer", url="u", location="Remote - US",
                    workplace="Remote", published=later, comp=[], text="", company="fresh")
        db.upsert_posting(c, p, later, first_poll_of_board=False)
        db.save_decision(c, p, Decision(True, "", "A", "remote", 0, 1.0, False), later)
        self.assertEqual(watchlist.demote_stale(c, NOW + timedelta(days=31)), 1)
        pri, rest = watchlist.tiers(c, NOW + timedelta(days=31))
        self.assertEqual([b.slug for b in pri + rest], ["fresh"])

    def test_sweep_queue_puts_never_swept_first_then_longest_since(self):
        c = fresh()
        pool = [Board("ashby", s) for s in ("a", "b", "c", "d")]
        watchlist.record_sweep(c, Board("ashby", "a"), 200, NOW - timedelta(days=2))
        watchlist.record_sweep(c, Board("ashby", "b"), 200, NOW - timedelta(days=3))
        watchlist.record_sweep(c, Board("ashby", "c"), 200, NOW - timedelta(hours=2))  # swept today: not again yet
        self.assertEqual([b.slug for b in watchlist.start_sweep(c, pool, NOW)["ashby"]], ["d", "b", "a"])

    def test_a_gone_board_is_skipped_for_30_days_then_tried_again(self):
        c = fresh()
        gone, bad = Board("lever", "gone"), Board("lever", "bad")
        watchlist.record_sweep(c, gone, 404, NOW)
        watchlist.record_sweep(c, bad, -3, NOW)  # bad JSON: tried again the next night
        self.assertEqual(list(watchlist.start_sweep(c, [gone, bad], NOW + timedelta(days=1))["lever"]), [bad])
        self.assertEqual(list(watchlist.start_sweep(c, [gone, bad], NOW + timedelta(days=31))["lever"]), [gone, bad])

    def test_a_host_failure_is_not_recorded_so_the_board_leads_the_next_queue(self):
        c = fresh()
        busy, done = Board("greenhouse", "busy"), Board("greenhouse", "done")
        watchlist.record_sweep(c, done, 200, NOW - timedelta(days=2))
        for status in (-1, 403, 429, 503):
            watchlist.record_sweep(c, busy, status, NOW)
        self.assertIsNone(c.execute("SELECT 1 FROM sweeps WHERE slug = 'busy'").fetchone())
        self.assertEqual(list(watchlist.start_sweep(c, [done, busy], NOW)["greenhouse"]), [busy, done])

    def test_sweep_queue_leaves_out_active_boards(self):
        c = fresh()
        watchlist.seed_active(c, seed_file([["ashby", "live", 1, "2026-11-18"]]), now=NOW)
        q = watchlist.start_sweep(c, [Board("ashby", "live"), Board("ashby", "idle")], NOW)
        self.assertEqual(list(q["ashby"]), [Board("ashby", "idle")])

    def test_rest_boards_stretch_so_every_one_is_polled_and_the_sweep_still_runs(self):
        # A tenth of the real scale: 15 priority boards every 30 s, 200 rest boards that would want every 180 s.
        cfg = replace(CFG, poll_priority_s=30, poll_rest_s=180, priority_cap_per_host=15)
        c = fresh()
        rows = [["greenhouse", f"p{i}", 1, "2026-11-18"] for i in range(15)]
        rows += [["greenhouse", f"r{i}", 1, "2026-09-01"] for i in range(200)]
        watchlist.seed_active(c, seed_file(rows), now=NOW)
        queue = {"greenhouse": deque(Board("greenhouse", f"s{i}") for i in range(1000))}
        every = watchlist.rest_interval(15, 200, cfg)
        self.assertAlmostEqual(every, 200 / 0.3, places=3)  # polls keep to 80% of one request a second
        polled, swept, t = set(), 0, NOW
        for _ in range(int(every * 1.1)):
            work = watchlist.next_work(c, "greenhouse", t, cfg, queue)
            if work and work[0] == "poll":
                watchlist.record_poll(c, work[1], 200, t)
                polled.add(work[1].slug)
            elif work:
                swept += 1
            t += timedelta(seconds=1)
        self.assertLessEqual({f"r{i}" for i in range(200)}, polled)
        self.assertGreater(swept, 0.1 * every)

    def test_the_configured_rest_cadence_holds_while_the_host_has_room(self):
        self.assertEqual(watchlist.rest_interval(150, 400, CFG), CFG.poll_rest_s)
        self.assertAlmostEqual(watchlist.rest_interval(400, 300, CFG), 3000)  # pinned boards past the cap: rest keeps 0.1/s

    def test_due_rest_boards_go_longest_waiting_first(self):
        c = fresh()
        watchlist.seed_active(c, seed_file([["ashby", "newer-match", 1, "2026-09-10"],
                                            ["ashby", "older-match", 1, "2026-09-01"]]), now=NOW)
        watchlist.record_poll(c, Board("ashby", "newer-match"), 200, NOW - timedelta(hours=1))
        watchlist.record_poll(c, Board("ashby", "older-match"), 200, NOW - timedelta(hours=3))
        self.assertEqual(watchlist.next_work(c, "ashby", NOW, CFG, {}), ("poll", Board("ashby", "older-match")))

    def test_a_worker_reuses_its_tiers_for_a_minute(self):
        c = fresh()
        watchlist.seed_active(c, seed_file([["ashby", "a", 1, "2026-11-18"]]), now=NOW)
        cache = watchlist.TierCache()
        self.assertEqual(watchlist.next_work(c, "ashby", NOW, CFG, {}, cache), ("poll", Board("ashby", "a")))
        watchlist.record_poll(c, Board("ashby", "a"), 200, NOW)
        c.execute("INSERT INTO boards (ats, slug, active, seed_last_match, added_at) VALUES ('ashby', 'b', 1, '2026-11-18', ?)",
                  (db.iso(NOW),))
        self.assertIsNone(watchlist.next_work(c, "ashby", NOW + timedelta(seconds=30), CFG, {}, cache))
        self.assertEqual(watchlist.next_work(c, "ashby", NOW + timedelta(seconds=60), CFG, {}, cache), ("poll", Board("ashby", "b")))

    def test_sweep_status_counts_by_host(self):
        c = fresh()
        watchlist.seed_active(c, seed_file([["ashby", "live", 1, "2026-11-18"]]), now=NOW)
        pool = [Board("ashby", s) for s in ("live", "a", "b", "gone", "new")] + [Board("lever", "l")]
        watchlist.record_sweep(c, Board("ashby", "a"), 200, NOW - timedelta(hours=3), promoted=True)
        watchlist.record_sweep(c, Board("ashby", "b"), 200, NOW - timedelta(days=2))
        watchlist.record_sweep(c, Board("ashby", "gone"), 404, NOW - timedelta(hours=5))
        s = watchlist.sweep_status(c, NOW, pool)
        self.assertEqual(s["ashby"], {"pool": 5, "never_swept": 1, "swept_24h": 2, "promoted_24h": 1, "gone": 1})
        self.assertEqual(s["lever"]["never_swept"], 1)


if __name__ == "__main__":
    unittest.main()
