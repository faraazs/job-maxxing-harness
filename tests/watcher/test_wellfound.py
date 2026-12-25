import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from watcher import db, feeds, wellfound
from watcher.config import load_config
from watcher.master import MasterFlags

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "watcher"))
import wellfound_mac  # noqa: E402

NOW = datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc)
CFG = load_config(env={})
FLAGS = MasterFlags(False, 130000)
TEXT = ("About the role. You will lead customer implementations of our API platform for enterprise clients, "
        "working with SQL, Python and REST integrations. This role is fully remote. 3+ years of experience. "
        "The base salary range is $140,000 - $170,000.") * 3

ALERT = """<https://angel.co>

Hi Sam! I've found 3 new jobs that might interest you!

 Ready to Interview Open to offers Closed to Offers

Implementation Engineer

Acme Robotics / 11-50 Employees

 $140–170k | Remote only, United States | 3 years of exp | Full-time

Actively Hiring B2B Growth Stage

Our Take

Acme builds things.

Learn More
<https://wellfound.com/jobs?from=email&job_listing_slug=4817723-implementation-engineer>

Growth Engineer

Sponsored Co / 11-50 Employees

 | Remote only, Everywhere | 1 years of exp | Full-time

Learn More
<https://wellfound.com/job_ads/email_clicks/eyJfcmFpbHMi>

Senior Machine Learning Engineer, Ranking

Quora / 201-500 Employees

 $190–275k | Remote, United States | years of exp | Full-time

Learn More
<https://wellfound.com/jobs?job_listing_slug=4823862-senior-ml-engineer>

Solutions Engineer

Beta / 1-10 Employees

 Onsite or remote, Minnesota, Remote (Everywhere) | Full-time

Learn More
<https://wellfound.com/jobs/4824083-solutions-engineer>
"""


def fresh():
    c = db.connect(":memory:")
    db.init_schema(c)
    return c


class FakeClient:
    def __init__(self, text=TEXT):
        self.text, self.calls = text, []

    def call(self, tool, args):
        self.calls.append((tool, args))
        if tool == "list-inbox-messages":
            return {"result": {"messages": [{"id": "m1", "receivedAt": "2026-11-30T12:00:00Z"}],
                               "pagination": {"totalPages": 1}}}
        if tool == "get-inbox-message":
            return {"result": {"body": ALERT}}
        if tool == "fetch-job-description":
            return {"result": {"jobDescription": self.text, "status": "success" if self.text else "failed"}}
        raise AssertionError(tool)


class ParseTest(unittest.TestCase):
    def test_parse_alert(self):
        jobs = wellfound.parse_alert(ALERT)
        self.assertEqual([j["id"] for j in jobs], ["4817723", "4823862", "4824083"])
        self.assertEqual(jobs[1]["company"], "Quora")  # a sponsored job's lines don't run into the next one
        a = jobs[0]
        self.assertEqual((a["title"], a["company"], a["size"], a["workplace"]),
                         ("Implementation Engineer", "Acme Robotics", "11-50", "Remote"))
        self.assertEqual(a["url"], "https://wellfound.com/jobs/4817723-implementation-engineer")
        self.assertEqual(a["comp"][0]["min"], 140000)
        self.assertEqual(a["comp"][0]["max"], 170000)
        self.assertEqual(jobs[2]["comp"], [])
        self.assertEqual(jobs[2]["workplace"], "Remote")

    def test_garbage(self):
        self.assertEqual(wellfound.parse_alert(""), [])
        self.assertEqual(wellfound.parse_alert("Learn More\n<https://wellfound.com/jobs/123456-x>"), [])


class TickTest(unittest.TestCase):
    def test_reads_mail_once_and_judges(self):
        c, client = fresh(), FakeClient()
        stats = wellfound.tick(c, NOW, CFG, FLAGS, client, {})
        self.assertEqual(stats["mail"], 1)
        self.assertEqual(stats["read"], 3)
        self.assertGreaterEqual(stats["judged"], 1)
        row = c.execute("SELECT ats, board, url FROM postings WHERE job_id = '4817723'").fetchone()
        self.assertEqual((row["ats"], row["board"]), ("tsenta", "wellfound"))
        self.assertIn("wellfound.com/jobs/4817723", row["url"])
        fetched = [a["url"] for t, a in client.calls if t == "fetch-job-description"]
        self.assertNotIn("https://wellfound.com/jobs/4823862-senior-ml-engineer", fetched)  # off-lane title
        again = wellfound.tick(c, NOW, CFG, FLAGS, FakeClient(), {})
        self.assertEqual(again["mail_seen"], 1)
        self.assertEqual(again["read"], 0)

    def test_no_text_is_counted(self):
        c = fresh()
        stats = wellfound.tick(c, NOW, CFG, FLAGS, FakeClient(text=None), {})
        self.assertGreaterEqual(stats["text:failed"], 1)
        self.assertEqual(stats["judged"], 0)

    def test_run_records_status(self):
        c = fresh()
        wellfound.run(c, NOW, CFG, FLAGS, lambda: FakeClient(), {})
        st = feeds.status(c)
        self.assertTrue(st["wellfound"]["ok"])
        self.assertEqual(st["wellfound"]["last_run"]["mail"], 1)
        self.assertIsNone(wellfound.run(c, NOW + timedelta(minutes=5), CFG, FLAGS, lambda: FakeClient(), {}))


class UploadTest(unittest.TestCase):
    JOB = {"id": "5137447", "slug": "implementation-engineer", "title": "Implementation Engineer", "company": "FDDHub",
           "location": "United States", "remote": True, "pay": "$140k – $170k", "date": "2026-11-30", "size": "1-10"}

    def test_validate(self):
        jobs, stats, why = wellfound.validate_upload({"jobs": [self.JOB], "stats": {"pages": 3}})
        self.assertIsNone(why)
        self.assertEqual(jobs[0]["comp"][0]["max"], 170000)
        self.assertEqual(jobs[0]["workplace"], "Remote")
        self.assertEqual(stats, {"pages": 3})
        self.assertIsNotNone(wellfound.validate_upload({"jobs": [{"id": "x", "title": "t", "slug": "s"}]})[2])
        self.assertIsNotNone(wellfound.validate_upload({"jobs": [dict(self.JOB, slug="a/b")]})[2])

    def test_ingest_then_drain(self):
        c = fresh()
        jobs, stats, _ = wellfound.validate_upload({"jobs": [self.JOB, dict(self.JOB, id="5137448", title="Data Scientist")]})
        out = wellfound.ingest_upload(c, NOW, CFG, FLAGS, jobs, {"pages": 2})
        self.assertEqual(out["pending"], 1)
        self.assertEqual(out["mac:pages"], 2)
        again = wellfound.ingest_upload(c, NOW, CFG, FLAGS, jobs[:1], {})
        self.assertEqual(again["seen_before"], 1)
        wellfound.drain(c, NOW, CFG, FLAGS, FakeClient())
        self.assertIsNotNone(c.execute("SELECT 1 FROM postings WHERE key = 'tsenta:wellfound:5137447'").fetchone())
        self.assertEqual(c.execute("SELECT COUNT(*) FROM wellfound_pending").fetchone()[0], 0)
        self.assertEqual(feeds.status(c)["wellfound_mac"]["today"]["judged"], 1)


class NextDataTest(unittest.TestCase):
    def test_apollo_cache(self):
        data = {"props": {"pageProps": {"apolloState": {"data": {
            "StartupResult:1": {"name": "FDDHub", "companySize": "SIZE_1_10",
                                "highlightedJobListings": [{"__ref": "JobListingSearchResult:9"}]},
            "JobListingSearchResult:9": {"id": "5137447", "slug": "agent-engineer", "title": "Agent Engineer",
                                         "remote": True, "locationNames": {"type": "json", "json": ["United States"]},
                                         "compensation": "$140k – $160k • 0.5%", "liveStartAt": 1764460800}}}}}}
        jobs = wellfound_mac.jobs_from_next_data(data)
        self.assertEqual(len(jobs), 1)
        j = jobs[0]
        self.assertEqual((j["company"], j["pay"], j["location"], j["date"]),
                         ("FDDHub", "$140k – $160k", "United States", "2025-11-30"))
        self.assertIsNone(wellfound.validate_upload({"jobs": jobs})[2])
        self.assertEqual(wellfound_mac.jobs_from_next_data({}), [])

    def test_remote_countries_fill_an_empty_location(self):
        data = {"apolloState": {"S:1": {"name": "FDDHub", "highlightedJobListings": [
            {"id": "5137447", "slug": "a", "title": "Agent Engineer", "remote": True, "locationNames": [],
             "acceptedRemoteLocationNames": ["United States"]}]}}}
        self.assertEqual(wellfound_mac.jobs_from_next_data(data)[0]["location"], "United States")

    def test_a_role_that_redirects_is_reported_and_not_read(self):
        class Page:
            opened = []

            def goto(self, url, **kw):
                self.opened.append(url)
                self.url = url.replace("/role/r/no-such-role", "/remote")
                return type("R", (), {"status": 200})()

            def content(self):
                return ""

            def evaluate(self, js):
                return json.dumps({"apolloState": {"S:1": {"name": "FDDHub", "highlightedJobListings": [
                    {"id": "5137447", "slug": "a", "title": "Agent Engineer"}]}}})

        jobs, stats, error = wellfound_mac.collect(Page(), ["no-such-role"], gap=(0, 0))
        self.assertEqual((jobs, stats["redirected:no-such-role"], error), ([], 1, None))
        jobs, stats, _ = wellfound_mac.collect(Page(), ["remote", "ai-engineer/new-york"], gap=(0, 0))
        self.assertEqual((len(jobs), stats.get("redirected")), (1, None))
        self.assertEqual(Page.opened[-1], "https://wellfound.com/role/l/ai-engineer/new-york")


if __name__ == "__main__":
    unittest.main()
