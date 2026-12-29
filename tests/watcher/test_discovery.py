import json
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Thread

from watcher import db, discovered, feeds, remote_boards, size, watchlist
from watcher.api import make_server
from watcher.config import load_config
from watcher.master import MasterFlags
from watcher.models import Board

NOW = datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc)
CFG = load_config(env={})
FLAGS = MasterFlags(True, 130000)  # lane B on, as in the live master
FULL, BATCH = "full-token", "batch-token"


def fresh():
    c = db.connect(":memory:")
    db.init_schema(c)
    return c


class DiscoveredTest(unittest.TestCase):
    def tearDown(self):
        size.set_discovered({})

    def test_validate_drops_bad_rows_and_repeats(self):
        rows, invalid, why = discovered.validate({"boards": [
            {"ats": "ashby", "slug": "Acme", "size": "small", "source": "yc"},
            {"ats": "Ashby", "slug": "acme"},  # the same board again
            {"ats": "greenhouse", "slug": "Beta"},
            {"ats": "workday", "slug": "x"},
            {"ats": "lever", "slug": "../etc"},
            "nope"]})
        self.assertIsNone(why)
        self.assertEqual(invalid, 3)
        self.assertEqual([r[0] for r in rows], [Board("ashby", "Acme"), Board("greenhouse", "beta")])
        self.assertEqual(rows[0][3], "small")

    def test_validate_rejects_a_bad_body(self):
        self.assertIsNotNone(discovered.validate({"x": 1})[2])
        self.assertIsNotNone(discovered.validate({"boards": [{}] * 501})[2])

    def test_ingest_counts_and_flags_a_sweep(self):
        c = fresh()
        c.execute("INSERT INTO boards (ats, slug, active) VALUES ('ashby', 'live', 1)")
        rows, _, _ = discovered.validate({"boards": [
            {"ats": "ashby", "slug": "live"}, {"ats": "lever", "slug": "inpool"}, {"ats": "ashby", "slug": "new", "size": "small"}]})
        out = discovered.ingest(c, NOW, rows, [Board("lever", "inpool")])
        self.assertEqual((out["added"], out["already_active"], out["already_in_pool"]), (1, 1, 1))
        self.assertTrue(discovered.take_pending(c))
        self.assertFalse(discovered.take_pending(c))
        again = discovered.ingest(c, NOW, rows, [])
        self.assertEqual((again["added"], again["already_discovered"]), (0, 3))
        self.assertFalse(discovered.take_pending(c))

    def test_size_feeds_the_small_company_window(self):
        c = fresh()
        rows, _, _ = discovered.validate({"boards": [{"ats": "ashby", "slug": "Tiny", "size": "small"}]})
        discovered.ingest(c, NOW, rows, [])
        self.assertEqual(size.size_class("ashby", "tiny", 400), "small")  # the routine's size beats the job count
        self.assertTrue(db.board_is_small(c, "ashby", "Tiny"))

    def test_later_size_fills_a_blank(self):
        c = fresh()
        discovered.ingest(c, NOW, discovered.validate({"boards": [{"ats": "lever", "slug": "x"}]})[0], [])
        out = discovered.ingest(c, NOW, discovered.validate({"boards": [{"ats": "lever", "slug": "x", "size": "mid"}]})[0], [])
        self.assertEqual(out["sizes_set"], 1)
        self.assertEqual(size.size_class("lever", "x", None), "mid")

    def test_pool_puts_discovered_boards_first_and_sweep_queues_them(self):
        c = fresh()
        discovered.ingest(c, NOW, discovered.validate({"boards": [{"ats": "ashby", "slug": "fresh-co"}]})[0], [])
        pool = watchlist.load_pool(conn=c)
        self.assertEqual(pool[0], Board("ashby", "fresh-co"))
        self.assertEqual(len(pool), len(set(pool)))
        q = watchlist.start_sweep(c, pool, NOW)
        self.assertEqual(q["ashby"][0], Board("ashby", "fresh-co"))

    def test_status(self):
        c = fresh()
        discovered.ingest(c, NOW, discovered.validate({"boards": [{"ats": "ashby", "slug": "a", "source": "yc"}]})[0], [])
        s = discovered.status(c, NOW + timedelta(hours=1))
        self.assertEqual((s["total"], s["added_24h"], s["active"], s["by_source"]), (1, 1, 0, {"yc": 1}))


class DiscoveredApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / "w.db"
        conn = db.connect(str(path))
        db.init_schema(conn)
        conn.close()
        self.srv = make_server(str(path), FULL, 0, batch_token=BATCH)
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()
        size.set_discovered({})

    def call(self, method, path, token, body=None):
        req = urllib.request.Request(self.base + path, data=body, method=method)
        req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, None

    def test_batch_token_puts_and_reads_boards(self):
        body = json.dumps({"boards": [{"ats": "ashby", "slug": "zzz-new-co-test", "source": "funding"}]}).encode()
        code, out = self.call("PUT", "/v1/boards/discovered", BATCH, body)
        self.assertEqual(code, 200)
        self.assertEqual((out["added"], out["received"]), (1, 1))
        code, got = self.call("GET", "/v1/boards/discovered", BATCH)
        self.assertEqual(code, 200)
        self.assertEqual(got["boards"], ["ashby/zzz-new-co-test"])
        self.assertEqual(self.call("GET", "/v1/status", BATCH)[0], 401)

    def test_bad_body_400(self):
        self.assertEqual(self.call("PUT", "/v1/boards/discovered", BATCH, b"not json")[0], 400)


REMOTIVE = json.dumps({"jobs": [
    {"title": "Solutions Engineer", "candidate_required_location": "USA", "company_name": "Acme",
     "url": "https://remotive.com/remote-jobs/x-1", "description": "Apply at https://jobs.ashbyhq.com/acme/0b6e8f2a-1111-2222-3333-444455556666 today"},
    {"title": "Senior Backend Engineer", "candidate_required_location": "USA", "company_name": "Beta", "url": "u",
     "description": "https://jobs.lever.co/beta/0b6e8f2a-1111-2222-3333-444455556666"},
    {"title": "Implementation Consultant", "candidate_required_location": "USA", "company_name": "Gamma",
     "url": "https://remotive.com/remote-jobs/x-3", "description": "no link"},
]})
REMOTEOK = json.dumps([{"legal": "terms"}, {"position": "Technical Account Manager", "company": "Delta", "location": "US",
                                            "apply_url": "https://boards.greenhouse.io/delta/jobs/123", "description": ""}])
RSS = """<rss><channel><item><title>Epsilon: Sales Engineer</title><region>USA Only</region>
<link>https://weworkremotely.com/x</link><description>&lt;a href="https://apply.workable.com/epsilon/j/ABC123/"&gt;</description></item>
</channel></rss>"""


class RemoteBoardsTest(unittest.TestCase):
    def feed_cfg(self, sources):
        return {"remote_enabled": True, "remote_every_s": 21600, "remote_sources": sources}

    def test_sources_activate_boards_of_matching_jobs(self):
        c = fresh()
        bodies = {"r": REMOTIVE, "o": REMOTEOK, "w": RSS}
        srcs = [{"name": "remotive", "kind": "remotive", "url": "r"}, {"name": "remoteok", "kind": "remoteok", "url": "o"},
                {"name": "wwr", "kind": "rss", "url": "w"}]
        stats = remote_boards.run(c, NOW, CFG, FLAGS, self.feed_cfg(srcs), get=lambda u: bodies[u])
        active = {(r[0], r[1]) for r in c.execute("SELECT ats, slug FROM boards WHERE active = 1")}
        self.assertEqual(active, {("ashby", "acme"), ("greenhouse", "delta"), ("workable", "epsilon")})
        self.assertEqual(stats["boards_added"], 3)
        self.assertEqual(stats["filtered"], 1)  # the backend engineer has no lane
        self.assertEqual(stats["no_board_link"], 1)
        self.assertTrue(feeds.status(c)["remote"]["ok"])

    def test_a_failing_source_does_not_stop_the_rest(self):
        c = fresh()

        def get(u):
            if u == "bad":
                raise OSError("down")
            return REMOTEOK
        stats = remote_boards.run(c, NOW, CFG, FLAGS, self.feed_cfg(
            [{"name": "remotive", "kind": "remotive", "url": "bad"}, {"name": "remoteok", "kind": "remoteok", "url": "o"}]), get=get)
        self.assertEqual(stats["remotive:error"], 1)
        self.assertEqual(stats["boards_added"], 1)
        self.assertFalse(feeds.status(c)["remote"]["ok"])

    def test_not_due_and_disabled(self):
        c = fresh()
        cfg = self.feed_cfg([{"name": "remoteok", "kind": "remoteok", "url": "o"}])
        self.assertIsNotNone(remote_boards.run(c, NOW, CFG, FLAGS, cfg, get=lambda u: REMOTEOK))
        self.assertIsNone(remote_boards.run(c, NOW + timedelta(hours=1), CFG, FLAGS, cfg, get=lambda u: REMOTEOK))
        self.assertIsNone(remote_boards.run(fresh(), NOW, CFG, FLAGS, {"remote_enabled": False}, get=lambda u: REMOTEOK))


if __name__ == "__main__":
    unittest.main()


class WhyTest(unittest.TestCase):
    def test_why_lists_a_companys_postings_with_their_fate(self):
        from watcher.models import Posting
        c = fresh()
        p = Posting(ats="ashby", board="Payscale", job_id="j1", title="Technical Account Manager", url="u",
                    location="Remote", workplace="Remote", published=NOW - timedelta(days=9), comp=[], text="x",
                    company="Payscale")
        db.upsert_posting(c, p, NOW, False)
        out = discovered.why(c, "Payscale", NOW, CFG)
        self.assertEqual(len(out["postings"]), 1)
        row = out["postings"][0]
        self.assertEqual(row["title"], "Technical Account Manager")
        self.assertEqual(row["fresh"], 0)  # nine days old: past the 7-day window
        self.assertFalse(out["in_cooldown"])

    def test_a_board_named_with_a_space_is_found_by_the_companys_name(self):
        c = fresh()
        feeds.discover_board(c, Board("ashby", "Acme%20AI"), NOW)
        self.assertEqual([b["slug"] for b in discovered.why(c, "Acme AI", NOW, CFG)["boards"]], ["Acme%20AI"])


class NearTitlesTest(unittest.TestCase):
    def test_counts_no_lane_titles_near_a_lane_in_an_allowed_place(self):
        from watcher.models import Posting
        from watcher.rules import Decision
        c = fresh()
        for i, (title, loc) in enumerate([("GTM Operations Manager", "Remote"), ("GTM Operations Manager", "Remote, US"),
                                          ("GTM Operations Manager", "London"), ("Barista", "Remote")]):
            p = Posting(ats="ashby", board="x", job_id=str(i), title=title, url="u", location=loc, workplace="Remote" if "Remote" in loc else "",
                        published=NOW, comp=[], text="x", company="X")
            db.upsert_posting(c, p, NOW, False)
            c.execute("INSERT INTO decisions (key, decided_at, keep, reason) VALUES (?,?,0,'no_lane')", (p.key, db.iso(NOW)))
        out = discovered.near_titles(c, NOW + timedelta(hours=1), CFG)
        self.assertEqual(out["titles"], [["gtm operations manager", 2]] if False else [("gtm operations manager", 2)])


class SeniorDrainTest(unittest.TestCase):
    def test_senior_and_staff_level_drops_are_judged_again_principal_ones_are_not(self):
        from watcher.models import Posting
        c = fresh()
        for jid, title in [("s", "Senior Forward Deployed Engineer"), ("t", "Staff Forward Deployed Engineer"),
                           ("p", "Principal Forward Deployed Engineer")]:
            p = Posting(ats="ashby", board="acme", job_id=jid, title=title, url="u", location="Remote", workplace="Remote",
                        published=NOW - timedelta(days=1), comp=[], text="x", company="Acme")
            db.upsert_posting(c, p, NOW, False)
            c.execute("INSERT INTO decisions (key, decided_at, keep, reason) VALUES (?,?,0,'level')", (p.key, db.iso(NOW)))
        keys = db.drain_candidates(c, Board("ashby", "acme"), NOW, 7)
        self.assertEqual(keys, {"ashby:acme:s", "ashby:acme:t"})

    def test_old_years_drops_are_judged_again_and_new_ones_are_not(self):
        from watcher.models import Posting
        c = fresh()
        for jid, at in [("old", "2026-12-20T00:00:00+00:00"), ("new", "2026-12-27T00:00:00+00:00")]:
            p = Posting(ats="ashby", board="acme", job_id=jid, title="Forward Deployed Engineer", url="u", location="Remote",
                        workplace="Remote", published=NOW - timedelta(days=1), comp=[], text="x", company="Acme")
            db.upsert_posting(c, p, NOW, False)
            c.execute("INSERT INTO decisions (key, decided_at, keep, reason) VALUES (?,?,0,'years')", (p.key, at))
        self.assertEqual(db.drain_candidates(c, Board("ashby", "acme"), NOW, 7), {"ashby:acme:old"})

    def test_titles_the_lanes_learned_are_judged_again_and_other_no_lane_drops_are_not(self):
        from watcher.models import Posting
        c = fresh()
        for jid, title, at in [("h", "Harness Engineer", "2026-12-28T00:00:00+00:00"),
                               ("n", "Harness Engineer", "2026-12-31T00:00:00+00:00"),
                               ("x", "Office Manager", "2026-12-28T00:00:00+00:00")]:
            p = Posting(ats="ashby", board="acme", job_id=jid, title=title, url="u", location="Remote", workplace="Remote",
                        published=NOW - timedelta(days=1), comp=[], text="x", company="Acme")
            db.upsert_posting(c, p, NOW, False)
            c.execute("INSERT INTO decisions (key, decided_at, keep, reason) VALUES (?,?,0,'no_lane')", (p.key, at))
        self.assertEqual(db.drain_candidates(c, Board("ashby", "acme"), NOW, 7), {"ashby:acme:h"})
