import json
import unittest
from datetime import datetime
from pathlib import Path

from tests.watcher.fakeserver import FakeServer, js
from watcher.http import UA, HostLimiter, get_json
from watcher.models import Board
from watcher.pollers import greenhouse_detail, job_detail, list_board, workable_detail

FX = Path(__file__).resolve().parent / "fixtures"


def fixture(name):
    return json.loads((FX / name).read_text())


def fake_get(payload, status=200):
    seen = []

    def get(url, limiter, timeout=30):
        seen.append(url)
        return status, payload
    get.seen = seen
    return get


class WorkableTest(unittest.TestCase):
    def test_widget_listing(self):
        get = fake_get(fixture("workable_widget.json"))
        status, posts = list_board(Board("workable", "acme"), HostLimiter(0.0), get=get)
        self.assertEqual(status, 200)
        self.assertEqual(get.seen, ["https://apply.workable.com/api/v1/widget/accounts/acme?details=true"])
        self.assertEqual(len(posts), 2)  # a job with no shortcode is skipped
        a, b = posts
        self.assertEqual((a.ats, a.board, a.job_id, a.company), ("workable", "acme", "AB12CD34EF", "Acme Logistics"))
        self.assertEqual(a.url, "https://apply.workable.com/acme/j/AB12CD34EF/")
        self.assertEqual((a.location, a.workplace), ("Austin, Texas, United States", "Remote"))
        self.assertEqual(a.published.isoformat(), "2026-11-25T00:00:00+00:00")  # a bare date is UTC, never naive
        self.assertIn("customer go-lives", a.text)
        self.assertEqual((b.location, b.workplace, b.text), ("Chicago, Illinois, United States", "", None))
        self.assertEqual(a.key, "workable:acme:AB12CD34EF")

    def test_detail_adds_text(self):
        get = fake_get({"title": "Solutions Engineer", "description": "<p>Demo the product.</p>", "requirements": "<ul><li>SQL</li></ul>",
                        "published": "2026-11-26T15:00:00.000Z"})
        status, p = job_detail(Board("workable", "acme"), "ZZ99", HostLimiter(0.0), get=get)
        self.assertEqual(get.seen, ["https://apply.workable.com/api/v2/accounts/acme/jobs/ZZ99"])
        self.assertEqual(status, 200)
        self.assertIn("Demo the product.", p.text)
        self.assertIn("SQL", p.text)

    def test_detail_failures(self):
        self.assertEqual(workable_detail(Board("workable", "x"), "1", HostLimiter(0.0), get=fake_get(None, status=429)), (429, None))
        self.assertEqual(workable_detail(Board("workable", "x"), "1", HostLimiter(0.0), get=fake_get({"title": "x"})), (-3, None))

    def test_merge_keeps_listing_location(self):
        from watcher.main import with_detail
        _, posts = list_board(Board("workable", "acme"), HostLimiter(0.0), get=fake_get(fixture("workable_widget.json")))
        _, full = workable_detail(Board("workable", "acme"), "ZZ99", HostLimiter(0.0), get=fake_get({"description": "Demo."}))
        p = with_detail(posts[1], full)
        self.assertEqual((p.location, p.text, p.company), ("Chicago, Illinois, United States", "Demo.", "Acme Logistics"))


class HttpTest(unittest.TestCase):
    def test_limiter_spacing(self):
        t = [100.0]
        slept = []

        def sleep(s):
            slept.append(s)
            t[0] += s

        lim = HostLimiter(1.0, clock=lambda: t[0], sleep=sleep)
        lim.wait("h")
        t[0] += 0.25
        lim.wait("h")
        lim.wait("other")
        self.assertEqual([round(s, 2) for s in slept], [0.75])

    def test_backoff_on_429(self):
        calls = {"n": 0}

        def route(h, body):
            calls["n"] += 1
            assert h.headers.get("User-Agent") == UA
            return js(429, {}) if calls["n"] == 1 else js(200, {"ok": 1})

        slept = []
        with FakeServer({("GET", "/x"): route}) as srv:
            out = get_json(srv.url + "/x", HostLimiter(0.0), sleep=slept.append)
        self.assertEqual(out, (200, {"ok": 1}))
        self.assertEqual(slept, [10])

    def test_gives_up_after_three(self):
        slept = []
        with FakeServer({("GET", "/x"): lambda h, b: js(503, {})}) as srv:
            status, data = get_json(srv.url + "/x", HostLimiter(0.0), sleep=slept.append)
        self.assertEqual((status, data, slept), (503, None, [10, 20]))

    def test_network_error_returns_minus_one(self):
        self.assertEqual(get_json("http://127.0.0.1:9/none", HostLimiter(0.0), timeout=2, sleep=lambda s: None), (-1, None))

    def test_bad_json_returns_minus_three(self):
        with FakeServer({("GET", "/x"): lambda h, b: (200, {"Content-Type": "application/json"}, b"<html>oops")}) as srv:
            self.assertEqual(get_json(srv.url + "/x", HostLimiter(0.0), sleep=lambda s: None), (-3, None))

    def test_404_returns_status_without_retry(self):
        slept = []
        with FakeServer({}) as srv:
            self.assertEqual(get_json(srv.url + "/missing", HostLimiter(0.0), sleep=slept.append)[0], 404)
        self.assertEqual(slept, [])


class PollerTest(unittest.TestCase):
    def test_greenhouse_list_maps(self):
        get = fake_get(fixture("greenhouse_list.json"))
        status, posts = list_board(Board("greenhouse", "kestrel"), HostLimiter(0.0), get=get)
        self.assertEqual(status, 200)
        self.assertEqual(get.seen, ["https://boards-api.greenhouse.io/v1/boards/kestrel/jobs"])
        p = posts[0]
        self.assertEqual((p.ats, p.board, p.job_id, p.title, p.company), ("greenhouse", "kestrel", "5450798008",
                                                                         "Applied AI Architect", "Kestrel"))
        self.assertEqual(p.location, "Sydney, Australia")
        self.assertIsNone(p.text)
        self.assertEqual(p.published, datetime.fromisoformat("2026-11-02T04:33:31-05:00"))

    def test_ashby_skips_unlisted(self):
        d = fixture("ashby_board.json")
        d["jobs"][0]["isListed"] = False
        status, posts = list_board(Board("ashby", "9fin"), HostLimiter(0.0), get=fake_get(d))
        self.assertEqual(len(posts), len(d["jobs"]) - 1)
        p = next(x for x in posts if x.title == "Customer Success Manager")
        self.assertTrue(p.comp and all(c.get("compensationType") == "Salary" for c in p.comp))
        self.assertTrue(p.text)
        self.assertEqual(p.company, "9fin")

    def test_lever_maps_salary(self):
        status, posts = list_board(Board("lever", "15five"), HostLimiter(0.0), get=fake_get(fixture("lever_postings.json")))
        p = posts[0]
        self.assertEqual(p.comp, [{"min": 98000, "max": 115000, "interval": "per-year-salary", "currency": "USD"}])
        self.assertEqual(p.workplace, "Remote")
        self.assertIn("US", p.location)

    def test_greenhouse_detail_questions_and_pay(self):
        get = fake_get(fixture("greenhouse_job.json"))
        status, p = greenhouse_detail(Board("greenhouse", "kestrel"), "5450798008", HostLimiter(0.0), get=get)
        self.assertEqual(status, 200)
        self.assertEqual(get.seen, ["https://boards-api.greenhouse.io/v1/boards/kestrel/jobs/5450798008"
                                    "?questions=true&pay_transparency=true"])
        self.assertIn("First Name *", p.questions)  # required questions carry a trailing " *"
        self.assertIn("Phone", p.questions)
        self.assertNotIn("<", p.text[:200])
        self.assertEqual(p.comp, [])

    def test_greenhouse_detail_says_why_it_failed(self):
        # The caller tells a rate limit or outage (the host's trouble) from a posting that is gone.
        for code in (429, 503, 404):
            self.assertEqual(greenhouse_detail(Board("greenhouse", "x"), "1", HostLimiter(0.0), get=fake_get(None, status=code)),
                             (code, None))

    def test_failed_list_returns_status_and_no_posts(self):
        self.assertEqual(list_board(Board("lever", "x"), HostLimiter(0.0), get=fake_get(None, status=404)), (404, []))


if __name__ == "__main__":
    unittest.main()
