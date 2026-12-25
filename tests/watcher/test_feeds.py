import json
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone

from watcher import api, db, feeds, linkedin
from watcher.config import load_config
from watcher.master import MasterFlags
from watcher.models import Board
from watcher.tsenta import TsentaError

NOW = datetime(2026, 11, 27, 18, 0, tzinfo=timezone.utc)
CFG = load_config(env={})
FLAGS = MasterFlags(False, 130000)
TEXT = ("About the role. You will lead customer implementations of our API platform for enterprise clients, "
        "working with SQL, Python and REST integrations. This role is fully remote. 3+ years of experience. "
        "The base salary range is $140,000 - $170,000.") * 3


def fresh():
    c = db.connect(":memory:")
    db.init_schema(c)
    return c


def job(id_, title="Implementation Engineer", url="https://acme.wd1.myworkdayjobs.com/ext/job/x_123", company="Acme",
        locs=("Remote",), wp="REMOTE", **kw):
    return {"id": id_, "title": title, "url": url, "companyName": company, "locations": list(locs), "workplaceType": wp,
            "datePosted": (NOW - timedelta(hours=5)).isoformat().replace("+00:00", "Z"), "salaryMin": "140000",
            "salaryMax": "170000", "salaryCurrency": "USD", "salaryPeriod": "yearly", "isSupportedAts": True, **kw}


class FakeClient:
    def __init__(self, jobs, texts=None, rest_404=False):
        self.jobs, self.texts, self.rest_404, self.calls = jobs, texts or {}, rest_404, []

    def call(self, tool, args):
        self.calls.append((tool, args))
        if self.rest_404:
            raise TsentaError(404, "not found")
        return self._answer(tool, args)

    def call_mcp(self, tool, args):
        self.calls.append(("mcp:" + tool, args))
        return {"tool": tool, "result": self._answer(tool, args)}

    def _answer(self, tool, args):
        if tool == "get-job-recommendations":
            return {"jobs": self.jobs if args["page"] == 1 else [], "hasMore": False}
        if tool == "get-jobs-by-ids":
            return {"jobs": [{"id": i, "description": "<p>" + self.texts.get(i, TEXT) + "</p>"} for i in args["jobIds"]]}
        raise AssertionError(tool)


class BoardUrlTest(unittest.TestCase):
    def test_board_links(self):
        cases = {
            "https://boards.greenhouse.io/cleartelligence/jobs/4519286009": Board("greenhouse", "cleartelligence"),
            "https://job-boards.greenhouse.io/Acme/jobs/123?gh_jid=123": Board("greenhouse", "acme"),
            "https://boards.greenhouse.io/embed/job_app?for=brex&token=1": Board("greenhouse", "brex"),
            "https://jobs.ashbyhq.com/Tabs/db654609-f62a-4642-a582-15e8001f86fb": Board("ashby", "Tabs"),
            "https://jobs.ashbyhq.com/coder/06090276-1849-437c-8f6c-255f388212e2/application": Board("ashby", "coder"),
            "https://jobs.lever.co/snaplogic/bff31334-0cec-4fc4-8eeb-4d49a116615f": Board("lever", "snaplogic"),
            "https://apply.workable.com/aretum/j/41351BEA56/apply": Board("workable", "aretum"),
        }
        for url, want in cases.items():
            self.assertEqual(feeds.board_from_url(url), want, url)

    def test_other_links_are_not_boards(self):
        for url in ("https://apply.workable.com/j/41351BEA56", "https://www.brex.com/careers/8963006002?gh_jid=8963006002",
                    "https://jobs.eu.lever.co/x/bff31334-0cec-4fc4-8eeb-4d49a116615f", "https://acme.wd1.myworkdayjobs.com/x"):
            self.assertIsNone(feeds.board_from_url(url), url)

    def test_apply_hosts(self):
        self.assertTrue(feeds.apply_host_ok("https://boeing.wd1.myworkdayjobs.com/external/job/1"))
        self.assertTrue(feeds.apply_host_ok("https://careers-quanta.icims.com/jobs/19715/x/job"))
        self.assertFalse(feeds.apply_host_ok("https://www.acme.com/careers/1"))
        self.assertFalse(feeds.apply_host_ok("https://evilmyworkdayjobs.com/x"))


class DiscoverTest(unittest.TestCase):
    def test_new_board_goes_on_the_priority_list(self):
        c = fresh()
        self.assertEqual(feeds.discover_board(c, Board("ashby", "Tabs"), NOW), 1)
        r = c.execute("SELECT active, seed_last_match FROM boards WHERE ats='ashby' AND slug='Tabs'").fetchone()
        self.assertEqual((r["active"], r["seed_last_match"]), (1, db.iso(NOW)))
        self.assertEqual(feeds.discover_board(c, Board("ashby", "tabs"), NOW), 0)  # case-insensitive, already active

    def test_inactive_pool_board_is_revived_under_its_own_spelling(self):
        c = fresh()
        c.execute("INSERT INTO boards (ats, slug, active, added_at, fail_count) VALUES ('ashby','Tabs',0,'2026-01-01T00:00:00+00:00',3)")
        self.assertEqual(feeds.discover_board(c, Board("ashby", "tabs"), NOW), 1)
        r = c.execute("SELECT slug, active, added_at, fail_count FROM boards WHERE ats='ashby'").fetchall()
        self.assertEqual([tuple(x) for x in r], [("Tabs", 1, db.iso(NOW), 0)])


ONE = dict(CFG.feeds, tsenta_split=False, tsenta_gap_s=0, tsenta_startup_types=[])  # the joined search, one query


class TsentaFeedTest(unittest.TestCase):
    def test_reads_one_search_per_title_and_dedupes(self):
        c = fresh()
        fc = dict(CFG.feeds, tsenta_search="implementation engineer|solutions engineer|implementation engineer", tsenta_pages=2,
                  tsenta_startup_types=[])
        client = FakeClient([job("a1")])
        slept = []
        stats = feeds.tsenta_tick(c, NOW, CFG, FLAGS, client, fc, sleep=slept.append)
        terms = [a["search"] for t, a in client.calls if t == "get-job-recommendations"]
        self.assertEqual(terms, ["implementation engineer", "solutions engineer"])  # hasMore false ends a title's pages
        self.assertEqual((stats["searches"], stats["read"], stats["seen_this_run"], stats["kept"]), (2, 2, 1, 1))
        self.assertEqual(slept, [2.0])

    def test_each_title_is_searched_again_among_startups(self):
        c = fresh()
        client = FakeClient([job("a1")])
        stats = feeds.tsenta_tick(c, NOW, CFG, FLAGS, client, dict(ONE, tsenta_startup_types=["early_startup"]))
        args = [a for t, a in client.calls if t == "get-job-recommendations"]
        self.assertEqual([a.get("companyTypes") for a in args], [None, ["early_startup"]])
        self.assertEqual((stats["startup_searches"], stats["startup_new"], stats["kept"]), (1, 0, 1))

    def test_a_job_dropped_under_the_old_years_limit_is_judged_again_once(self):
        c = fresh()
        client = FakeClient([job("a1")], texts={"a1": TEXT + " Requires 8+ years of experience."})
        feeds.tsenta_tick(c, NOW, CFG, FLAGS, client, ONE)
        self.assertEqual(feeds.tsenta_tick(c, NOW, CFG, FLAGS, client, ONE)["known"], 1)
        c.execute("UPDATE decisions SET keep = 0, reason = 'years'")
        later = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
        stats = feeds.tsenta_tick(c, later, CFG, FLAGS, client, ONE)
        self.assertEqual((stats["judged"], stats["drop:years"]), (1, 0))
        self.assertEqual(feeds.tsenta_tick(c, later, CFG, FLAGS, client, ONE)["known"], 1)

    def test_indeed_jobs_are_counted_and_judged(self):
        c = fresh()
        stats = feeds.tsenta_tick(c, NOW, CFG, FLAGS, FakeClient([job("i1", url="https://www.indeed.com/viewjob?jk=1",
                                                                     source="indeed")]), ONE)
        self.assertEqual((stats["indeed"], stats["kept"]), (1, 1))

    def test_routes_boards_judges_others_and_skips_reach_and_duplicates(self):
        c = fresh()
        c.execute("INSERT INTO postings (key, ats, board, job_id, company, company_key, title, norm_title, closed_at) "
                  "VALUES ('greenhouse:brex:8963006002','greenhouse','brex','8963006002','Brex','brex','x','x',NULL)")
        jobs = [job("a1"),
                job("b1", url="https://jobs.ashbyhq.com/crucibl/eb7299ea-602e-4b85-806c-f27b19c890d6"),
                job("c1", company="Kestrel", url="https://kestrel.wd1.myworkdayjobs.com/x"),
                job("d1", company="Brex", title="Implementation Consultant",
                    url="https://www.brex.com/careers/8963006002?gh_jid=8963006002"),
                job("e1", title="Software Engineer"),
                job("f1", isSupportedAts=False)]
        client = FakeClient(jobs)
        stats = feeds.tsenta_tick(c, NOW, CFG, FLAGS, client, ONE)
        self.assertEqual(stats["read"], 6)
        self.assertEqual((stats["on_board"], stats["boards_added"], stats["reach_company"], stats["duplicate"],
                          stats["filtered"], stats["unsupported"], stats["judged"]), (1, 1, 1, 1, 1, 1, 1))
        self.assertEqual(stats["kept"], 1, dict(stats))
        self.assertTrue(c.execute("SELECT 1 FROM boards WHERE ats='ashby' AND slug='crucibl' AND active=1").fetchone())
        row = c.execute("SELECT p.url, p.workplace, d.keep, d.lane FROM postings p JOIN decisions d ON d.key=p.key "
                        "WHERE p.key='tsenta:feed:a1'").fetchone()
        self.assertEqual(tuple(row), ("https://acme.wd1.myworkdayjobs.com/ext/job/x_123", "Remote", 1, "A"))
        self.assertTrue(c.execute("SELECT 1 FROM posting_text WHERE key='tsenta:feed:a1'").fetchone())
        self.assertEqual([t for t, _ in client.calls], ["get-job-recommendations", "get-jobs-by-ids"])
        again = feeds.tsenta_tick(c, NOW, CFG, FLAGS, FakeClient(jobs), ONE)
        self.assertEqual((again["known"], again["judged"]), (1, 0))

    def test_kept_feed_job_is_eligible_for_tailoring(self):
        from watcher import tailor_queue
        c = fresh()
        feeds.tsenta_tick(c, NOW, CFG, FLAGS, FakeClient([job("a1")]), ONE)
        self.assertIn("tsenta:feed:a1", [r["key"] for r in tailor_queue._eligible(c, NOW, CFG)])

    def test_small_company_feed_job_gets_the_seven_day_window(self):
        from watcher import tailor_queue
        c = fresh()
        old = (NOW - timedelta(days=5)).isoformat().replace("+00:00", "Z")
        feeds.tsenta_tick(c, NOW, CFG, FLAGS, FakeClient([job("s1", company="1Mind", datePosted=old),
                                                          job("b1", company="Bigco", datePosted=old)]), ONE)
        import dataclasses
        keys = [r["key"] for r in tailor_queue._eligible(c, NOW, dataclasses.replace(CFG, feed_small_window=False, apply_max_age_days=3))]
        self.assertIn("tsenta:feed:s1", keys)  # 1Mind is small in company-size.csv: 7 days
        self.assertNotIn("tsenta:feed:b1", keys)  # unknown size: 3 days
        self.assertTrue(db.posting_is_small(c, "tsenta", "feed", "1Mind"))

    def test_feed_small_window_gives_every_feed_job_seven_days(self):
        import dataclasses
        from watcher import tailor_queue
        c = fresh()
        old = (NOW - timedelta(days=5)).isoformat().replace("+00:00", "Z")
        feeds.tsenta_tick(c, NOW, CFG, FLAGS, FakeClient([job("b1", company="Bigco", datePosted=old)]), ONE)
        wide = dataclasses.replace(CFG, feed_small_window=True, apply_max_age_days=3)
        self.assertIn("tsenta:feed:b1", [r["key"] for r in tailor_queue._eligible(c, NOW, wide)])
        narrow = dataclasses.replace(CFG, feed_small_window=False, apply_max_age_days=3)
        self.assertNotIn("tsenta:feed:b1", [r["key"] for r in tailor_queue._eligible(c, NOW, narrow)])

    def test_falls_back_to_mcp(self):
        c = fresh()
        client = FakeClient([job("a1")], rest_404=True)
        stats = feeds.tsenta_tick(c, NOW, CFG, FLAGS, client, ONE)
        self.assertEqual(stats["kept"], 1)

    def test_run_records_status_and_waits_its_cadence(self):
        c = fresh()
        st = feeds.run_tsenta(c, NOW, CFG, FLAGS, lambda: FakeClient([job("a1")]), ONE)
        self.assertEqual(st["kept"], 1)
        self.assertIsNone(feeds.run_tsenta(c, NOW + timedelta(minutes=5), CFG, FLAGS, lambda: FakeClient([]), ONE))
        s = feeds.status(c)
        self.assertEqual(s["tsenta"]["today"]["kept"], 1)
        self.assertEqual(s["open_kept"], {"tsenta": 1})

    def test_a_failure_is_recorded_not_raised(self):
        class Boom(FakeClient):
            def call(self, tool, args):
                raise TsentaError(500, "down")
        c = fresh()
        self.assertIsNone(feeds.run_tsenta(c, NOW, CFG, FLAGS, lambda: Boom([]), ONE))
        self.assertFalse(feeds.status(c)["tsenta"]["ok"])

    def test_hourly_pay_is_marked_hourly(self):
        p = feeds.tsenta_posting(job("h", salaryMin="30", salaryMax="35", salaryPeriod="hourly"))
        self.assertEqual(p.comp[0]["interval"], "per hour")


CARD = """<li><div class="base-card base-search-card job-search-card" data-entity-urn="urn:li:jobPosting:{id}">
<a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/x-{id}?position=1"></a>
<h3 class="base-search-card__title">
          {title}
        </h3>
<h4 class="base-search-card__subtitle"><a class="hidden-nested-link" href="https://www.linkedin.com/company/x">{company}</a></h4>
<div class="base-search-card__metadata"><span class="job-search-card__location">{loc}</span>
<time class="job-search-card__listdate--new" datetime="2026-11-27">2 hours ago</time></div></div></li>"""
JOBPAGE = """<html><code id="applyUrl" style="display: none"><!--"https://www.linkedin.com/jobs/view/externalApply/{id}?url={url}&amp;urlHash=abc"--></code>
<div class="show-more-less-html__markup show-more-less-html__markup--clamp-after-5">{text}</div></html>"""
EASY = """<html><button class="apply-button">Easy Apply</button><div class="show-more-less-html__markup">{text}</div></html>"""


def search_page(cards):
    return "".join(CARD.format(**c) for c in cards)


class LinkedInTest(unittest.TestCase):
    def test_parse_search_and_job(self):
        cards = linkedin.parse_search(search_page([{"id": "41", "title": "Solutions &amp; Implementation Engineer",
                                                     "company": "Acme &amp; Co", "loc": "New York, NY"}]))
        self.assertEqual(cards, [{"id": "41", "title": "Solutions & Implementation Engineer", "company": "Acme & Co",
                                  "location": "New York, NY", "date": "2026-11-27"}])
        import urllib.parse
        page = JOBPAGE.format(id="41", url=urllib.parse.quote("https://jobs.lever.co/acme/bff31334-0cec-4fc4-8eeb-4d49a116615f", safe=""),
                              text="<p>Hello <b>world</b></p>")
        text, link = linkedin.parse_job(page)
        self.assertEqual(link, "https://jobs.lever.co/acme/bff31334-0cec-4fc4-8eeb-4d49a116615f")
        self.assertIn("Hello", text)
        self.assertEqual(linkedin.parse_job(EASY.format(text="x"))[1], None)

    def test_job_page_is_the_full_page_with_the_apply_link(self):
        # the guest API fragment (jobs-guest/jobs/api/jobPosting/) has no applyUrl, so every job looked like Easy Apply
        self.assertEqual(linkedin.JOB, "https://www.linkedin.com/jobs/view/")

    def _get(self, pages, jobs, calls):
        import urllib.parse

        def get(url):
            calls.append(url)
            if url.startswith(linkedin.SEARCH):
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
                return 200, search_page(pages.get((q["keywords"][0], "f_WT" in q, q["start"][0]), []))
            jid = url.rsplit("/", 1)[1]
            return jobs[jid]
        return get

    def test_tick_routes_cards(self):
        import urllib.parse
        q = lambda u: urllib.parse.quote(u, safe="")
        cards = [{"id": "1", "title": "Implementation Engineer", "company": "Acme", "loc": "United States"},
                 {"id": "2", "title": "Solutions Architect", "company": "Beta", "loc": "United States"},
                 {"id": "3", "title": "Implementation Engineer", "company": "Gamma", "loc": "United States"},
                 {"id": "4", "title": "Software Engineer", "company": "Delta", "loc": "United States"},
                 {"id": "5", "title": "Implementation Engineer", "company": "Eps", "loc": "United States"}]
        jobs = {"1": (200, JOBPAGE.format(id="1", url=q("https://acme.wd5.myworkdayjobs.com/ext/job/ie_1"), text=TEXT)),
                "2": (200, JOBPAGE.format(id="2", url=q("https://job-boards.greenhouse.io/beta/jobs/77"), text=TEXT)),
                "3": (200, EASY.format(text=TEXT)),
                "5": (200, JOBPAGE.format(id="5", url=q("https://eps.com/careers/5"), text=TEXT))}
        calls = []
        fc = dict(CFG.feeds, linkedin_queries=["implementation engineer"], linkedin_pages=1)
        c = fresh()
        stats = linkedin.tick(c, NOW, CFG, FLAGS, fc, get=self._get({("implementation engineer", True, "0"): cards}, jobs, calls))
        self.assertEqual((stats["read"], stats["filtered"], stats["easy_apply"], stats["boards_added"],
                          stats["unsupported_host"], stats["kept"]), (5, 1, 1, 1, 1, 1), dict(stats))
        row = c.execute("SELECT p.url, p.workplace, d.keep FROM postings p JOIN decisions d ON d.key = p.key "
                        "WHERE p.key='linkedin:search:1'").fetchone()
        self.assertEqual(tuple(row), ("https://acme.wd5.myworkdayjobs.com/ext/job/ie_1", "Remote", 1))
        self.assertTrue(c.execute("SELECT 1 FROM boards WHERE ats='greenhouse' AND slug='beta'").fetchone())
        n = len(calls)
        stats = linkedin.tick(c, NOW, CFG, FLAGS, fc, get=self._get({("implementation engineer", True, "0"): cards}, jobs, calls))
        self.assertEqual(len(calls) - n, 2)  # only the two searches: every job page was read once already
        self.assertEqual(stats["seen_before"], 4)

    def test_blocked_backs_off_an_hour(self):
        c = fresh()
        fc = dict(CFG.feeds, linkedin_queries=["x"], linkedin_enabled=True)
        linkedin.run(c, NOW, CFG, FLAGS, fc, get=lambda url: (999, None))
        s = feeds.status(c)["linkedin"]
        self.assertFalse(s["ok"])
        self.assertEqual(s["backoff_until"], db.iso(NOW + timedelta(hours=1)))
        called = []
        self.assertIsNone(linkedin.run(c, NOW + timedelta(minutes=90), CFG, FLAGS, fc,
                                       get=lambda url: called.append(url) or (200, "")) and None)
        self.assertTrue(called)  # past the backoff and the cadence, it tries again
        self.assertIsNone(linkedin.run(c, NOW + timedelta(minutes=30), CFG, FLAGS, fc, get=lambda url: 1 / 0))


class StatusTest(unittest.TestCase):
    def test_status_has_feeds(self):
        c = fresh()
        self.assertIn("feeds", api.status(c, NOW, env={}))


if __name__ == "__main__":
    unittest.main()


class MacUploadTest(unittest.TestCase):
    FULL, BATCH = "full-token", "batch-token"

    def setUp(self):
        import tempfile
        from pathlib import Path
        from threading import Thread
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "w.db"
        c = db.connect(str(self.path))
        db.init_schema(c)
        c.close()
        self.srv = api.make_server(str(self.path), self.FULL, 0, batch_token=self.BATCH)
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def put(self, payload, token=FULL):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.base + "/v1/feeds/linkedin", data=json.dumps(payload).encode(), method="PUT")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_upload_is_judged_and_needs_the_full_token(self):
        jobs = [{"id": "4100000001", "title": "Implementation Engineer", "company": "Acme", "location": "United States",
                 "remote": True, "date": "2026-11-27", "link": "https://acme.wd5.myworkdayjobs.com/ext/job/1", "text": TEXT},
                {"id": "4100000002", "title": "Solutions Architect", "company": "Beta", "location": "United States",
                 "remote": True, "date": "2026-11-27", "link": "https://jobs.lever.co/beta/bff31334-0cec-4fc4-8eeb-4d49a116615f",
                 "text": TEXT},
                {"id": "4100000003", "title": "Implementation Engineer", "company": "Gamma", "location": "United States",
                 "remote": True, "date": "2026-11-27", "link": None, "text": TEXT}]
        self.assertEqual(self.put({"jobs": jobs}, token=self.BATCH)[0], 401)
        self.assertEqual(self.put({"jobs": [{"id": "x"}]})[0], 400)
        code, out = self.put({"jobs": jobs, "stats": {"searches": 46, "read": 300}})
        self.assertEqual(code, 200)
        self.assertEqual((out["uploaded"], out["kept"], out["boards_added"], out["easy_apply"], out["mac:searches"]),
                         (3, 1, 1, 1, 46), out)
        code, out = self.put({"jobs": jobs[:1], "error": "LinkedIn answered 429"})
        self.assertEqual(out["seen_before"], 1)
        c = db.connect(str(self.path))
        s = feeds.status(c)["linkedin"]
        c.close()
        self.assertEqual((s["ok"], s["error"], s["today"]["kept"], s["today"]["uploaded"]), (False, "LinkedIn answered 429", 1, 4))


class MacCollectTest(unittest.TestCase):
    def test_collect_reads_new_cards_once_and_stops_when_refused(self):
        import urllib.parse
        from tools.watcher import linkedin_mac
        q = lambda u: urllib.parse.quote(u, safe="")
        cards = [{"id": "11", "title": "Implementation Engineer", "company": "Acme", "loc": "United States"},
                 {"id": "12", "title": "Software Engineer", "company": "Delta", "loc": "United States"}]
        calls = []

        def get(url):
            calls.append(url)
            if url.startswith(linkedin.SEARCH):
                return (200, search_page(cards)) if "f_WT" in url else (429, None)
            return 200, JOBPAGE.format(id="11", url=q("https://acme.wd5.myworkdayjobs.com/ext/job/ie_1"), text=TEXT)
        seen = {}
        jobs, stats, error = linkedin_mac.collect(CFG, FLAGS, ["implementation engineer"], seen, get=get, pages=1, now=5)
        self.assertEqual(error, "LinkedIn answered 429")
        self.assertEqual([(j["id"], j["remote"], j["link"]) for j in jobs],
                         [("11", True, "https://acme.wd5.myworkdayjobs.com/ext/job/ie_1")])
        self.assertEqual((seen, stats["filtered"], stats["job_pages"]), ({"11": 5}, 1, 1))
        jobs, stats, _ = linkedin_mac.collect(CFG, FLAGS, ["implementation engineer"], seen, get=get, pages=1, now=6)
        self.assertEqual((jobs, stats["seen_before"]), ([], 1))

    def test_seen_file_drops_old_entries(self):
        import tempfile
        from pathlib import Path
        from tools.watcher import linkedin_mac
        p = Path(tempfile.mkdtemp()) / "seen.json"
        linkedin_mac.save_seen({"1": 0, "2": 100 * 86400}, p)
        self.assertEqual(linkedin_mac.load_seen(p, now=100 * 86400 + 1), {"2": 100 * 86400})
