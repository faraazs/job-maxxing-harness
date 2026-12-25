import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tailor"))
import client  # noqa: E402
from watcher import api  # noqa: E402
import run_batch  # noqa: E402
import runlog_stats  # noqa: E402

BID = "b20261122030000abcd"
JOBS = [
    {"key": "ashby:larkspur:1", "slug": "ashby-larkspur-1", "company": "Larkspur", "title": "Analytics Engineer",
     "url": "https://jobs.example/larkspur/1", "location": "United States", "workplace": "Remote",
     "published": "2026-11-01T00:00:00+00:00", "lane": "E", "loc_key": "remote", "letter": False, "questions": [],
     "comp": [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 120000, "maxValue": 150000}],
     "text": "Model data in dbt and SQL. 3+ years of experience. You will do a take-home exercise."},
    {"key": "ashby:far:2", "slug": "ashby-far-2", "company": "Far", "title": "Implementation Engineer",
     "url": "https://jobs.example/far/2", "location": "Seattle, WA", "workplace": "OnSite",
     "published": "2026-11-20T00:00:00+00:00", "lane": "A", "loc_key": None, "letter": False, "questions": [],
     "comp": [], "text": "On site in Seattle."},
]


class FakeService:
    def __init__(self, engine="skill"):
        svc = self
        self.engine = engine
        self.puts, self.headers, self.put_codes, self.rejected = [], [], [], []  # put_codes: next PUT replies

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                svc.headers.append(dict(self.headers))
                body = json.dumps({"id": BID, "engine": svc.engine, "cover_letter_policy": "required_only", "jobs": JOBS}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_PUT(self):
                svc.headers.append(dict(self.headers))
                n = int(self.headers["Content-Length"])
                raw = self.rfile.read(n)
                payload = json.loads(raw)
                _, why = api._decode_result(raw)  # the service's own validation: the contract, not just any JSON
                if why:
                    svc.rejected.append(why)
                code = svc.put_codes.pop(0) if svc.put_codes else (400 if why else 200)
                if code != 200:
                    self.send_response(code)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                svc.puts.append((self.path, payload))
                body = b'{"fit": 50, "would_apply": true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


class Harness:
    def setUp(self):
        self.svc = FakeService()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        git(self.root, "init", "-q")
        (self.root / ".gitignore").write_text("applications/_*/\n")
        (self.root / "tracked.txt").write_text("original\n")
        git(self.root, "add", ".")
        git(self.root, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "-m", "init")
        os.environ["TAILOR_FAKE_CHECK"] = "pass"

    def tearDown(self):
        self.svc.close()
        self.tmp.cleanup()
        os.environ.pop("TAILOR_FAKE_CHECK", None)
        self.assertEqual(self.svc.rejected, [])  # every result run_batch posted, the real API would accept

    def run_cmd(self, fn, *args, **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fn(BID, self.root, self.svc.base, *args, **kw)
        return code, out.getvalue()

    def bdir(self):
        return self.root / "applications" / f"_batch-{BID}"


class RunBatchTest(Harness, unittest.TestCase):
    def test_location_line_table(self):
        self.assertEqual(run_batch.location_line("remote", "Remote"), ("remote", "Denver, CO"))
        self.assertEqual(run_batch.location_line("nyc", "Hybrid"), ("hybrid", "New York, NY (relocating)"))
        self.assertEqual(run_batch.location_line("la", "OnSite"), ("onsite", "Los Angeles, CA (relocating)"))
        self.assertEqual(run_batch.location_line("sf", ""), ("onsite", "San Francisco, CA (relocating)"))
        self.assertEqual(run_batch.location_line("home", "Hybrid"), ("hybrid", "Denver, CO"))
        for k, line in [("san_diego", "San Diego, CA"), ("austin", "Austin, TX"), ("miami", "Miami, FL"), ("chicago", "Chicago, IL")]:
            self.assertEqual(run_batch.location_line(k, "OnSite")[1], f"{line} (relocating)")
        self.assertIsNone(run_batch.location_line(None, "OnSite"))
        self.assertIsNone(run_batch.location_line("atlantis", "OnSite"))

    def test_bad_batch_id_refused(self):
        with self.assertRaises(SystemExit):
            run_batch.prepare("../etc", self.root, self.svc.base)

    def test_prepare_writes_folders_and_posting_md_format(self):
        code, out = self.run_cmd(run_batch.prepare)
        self.assertEqual(code, 0)
        larkspur, far = self.bdir() / "ashby-larkspur-1", self.bdir() / "ashby-far-2"
        self.assertEqual(out.splitlines(), [f"SKILL {larkspur}", f"STOPPED {far}"])
        md = (larkspur / "posting.md").read_text()
        self.assertTrue(md.startswith("# Analytics Engineer\n\n- **Company:** Larkspur\n- **URL:** https://jobs.example/larkspur/1\n"
                                      "- **Pay range:** $120K – $150K\n- **Location:** United States\n- **Workplace type:** Remote\n"
                                      "- **Published:** 2026-11-01\n- **Structured comp:** [{"))
        self.assertIn("\n## Posting text\n\nModel data in dbt and SQL.", md)
        job = json.loads((larkspur / "job.json").read_text())
        self.assertEqual((job["work_mode"], job["location_line"], job["salary_max"], job["lane"]), ("remote", "Denver, CO", 150000, "E"))
        self.assertTrue((far / "notes.md").read_text().startswith("Not built: location outside the user's list"))
        st = json.loads((self.bdir() / "state.json").read_text())
        self.assertEqual(set(st["jobs"]), {"ashby-larkspur-1", "ashby-far-2"})

    def test_a_zoned_remote_job_gets_the_home_city_zone(self):
        zones = [{"min_cents": 15000000, "max_cents": 28000000, "currency_type": "USD",
                  "title": "Zone 1: San Francisco Bay Area, New York City Boroughs"},
                 {"min_cents": 13000000, "max_cents": 23000000, "currency_type": "USD", "title": "Zone 3: Colorado, Illinois"}]
        zoned = dict(JOBS[0], key="greenhouse:z:3", slug="greenhouse-z-3", comp=zones)
        with mock.patch(f"{__name__}.JOBS", [zoned]):
            self.run_cmd(run_batch.prepare)
        f = self.bdir() / "greenhouse-z-3"
        self.assertEqual(json.loads((f / "job.json").read_text())["salary_max"], 230000)
        self.assertIn("- **Pay range:** $130K – $230K (Zone 3: Colorado, Illinois)\n", (f / "posting.md").read_text())
        notes = (f / "notes.md").read_text()
        self.assertIn("- Salary max: 230000 (posted $130K – $230K for Zone 3: Colorado, Illinois, the range for where you "
                      "apply from)", notes)
        self.assertNotIn("none names", notes)

    def test_a_total_pay_range_takes_off_an_assumed_ten_percent_bonus(self):
        text = ("The compensation range below reflects the expected total target compensation (TTC), inclusive of base "
                "pay and a performance-based bonus. Pay: $90,000 - $110,000 USD")
        with mock.patch(f"{__name__}.JOBS", [dict(JOBS[0], comp=[], text=text)]):
            self.run_cmd(run_batch.prepare)
        f = self.bdir() / "ashby-larkspur-1"
        self.assertEqual(json.loads((f / "job.json").read_text())["salary_max"], 100000)
        notes = (f / "notes.md").read_text()
        self.assertIn("- Salary max: 100000 (posted $90K – $110K, total pay with bonus; the top less an assumed 10% "
                      "bonus)", notes)
        self.assertNotIn("Confirm the number", notes)

    def test_no_pay_posted_takes_the_watchers_estimate(self):
        cases = [({"lo": 120000, "hi": 160000, "answer": 150000, "basis": "company", "n": 2},
                  "- Salary max: 150000 (no range posted; estimated from 2 postings with pay for this kind of role at Larkspur, "
                  "$120K – $160K, three-quarters up)"),
                 ({"lo": 90000, "hi": 120000, "answer": 130000, "basis": "market", "n": 7},
                  "- Salary max: 130000 (no range posted; estimated from 7 companies' postings with pay for lane E at this "
                  "level, $90K – $120K, three-quarters up, raised to the salary floor)"),
                 ({"lo": 150000, "hi": 190000, "answer": 180000, "basis": "lane", "n": 6},
                  "- Salary max: 180000 (no range posted; estimated from 6 companies' postings with pay for lane E at any "
                  "level, $150K – $190K, three-quarters up)"),
                 ({"lo": None, "hi": None, "answer": 130000, "basis": "floor", "n": 0},
                  "- Salary max: 130000 (no range posted and no similar postings with pay; the salary floor)")]
        for est, line in cases:
            with self.subTest(est["basis"]), mock.patch(f"{__name__}.JOBS", [dict(JOBS[0], comp=[], text="Pay: competitive.",
                                                                                pay_estimate=est)]):
                self.run_cmd(run_batch.prepare)
                f = self.bdir() / "ashby-larkspur-1"
                job = json.loads((f / "job.json").read_text())
                self.assertEqual((job["salary_max"], job["no_posted_range"], job["salary_estimate"]),
                                 (est["answer"], True, est["basis"]))
                self.assertIn(line + "\n", (f / "notes.md").read_text())
                self.assertIn("- **Pay range:** not posted\n", (f / "posting.md").read_text())

    def test_no_pay_posted_and_no_estimate_leaves_the_salary_out(self):
        with mock.patch(f"{__name__}.JOBS", [dict(JOBS[0], comp=[], text="Pay: competitive.")]):
            self.run_cmd(run_batch.prepare)
        job = json.loads((self.bdir() / "ashby-larkspur-1" / "job.json").read_text())
        self.assertEqual((job["salary_max"], job["no_posted_range"], job.get("salary_estimate")), (None, True, None))

    def test_several_ranges_with_no_place_are_flagged(self):
        text = "Level II: $120,000 – $140,000\nLevel III: $140,000 – $170,000"
        with mock.patch(f"{__name__}.JOBS", [dict(JOBS[0], comp=[], text=text)]):
            self.run_cmd(run_batch.prepare)
        notes = (self.bdir() / "ashby-larkspur-1" / "notes.md").read_text()
        self.assertIn("- Salary: the posting lists 2 pay ranges and none names where you apply from; job.json uses the "
                      "first. Confirm the number before sending.", notes.split("## Check before sending", 1)[1])

    def test_notes_skeleton_has_template_headings(self):
        self.run_cmd(run_batch.prepare)
        notes = (self.bdir() / "ashby-larkspur-1" / "notes.md").read_text()
        for h in ["# Notes: Larkspur, Analytics Engineer", "## Fit verdict", "## Choices", "## Keywords matched", "## Keywords missed",
                  "## Tool swaps", "## Numbers used", "## Trimmed by build.py", "## Check before sending"]:
            self.assertIn(h, notes)
        self.assertIn("Denver, CO", notes)
        self.assertIn("Years asked: 3", notes)
        self.assertIn("Interview signal: practical", notes)
        self.assertNotIn("<", notes)

    def test_finish_posts_done_on_pass(self):
        self.run_cmd(run_batch.prepare)
        larkspur = self.bdir() / "ashby-larkspur-1"
        (larkspur / "resume.pdf").write_bytes(b"%PDF")
        with open(larkspur / "notes.md", "a") as f:
            f.write("\nCoverage: 9 of 12 (75%)\n")
        code, out = self.run_cmd(run_batch.finish)
        self.assertEqual(code, 0)
        posts = {p.rsplit("/", 1)[1]: b for p, b in self.svc.puts}
        self.assertEqual(posts["ashby-larkspur-1"]["state"], "done")
        self.assertIsNone(posts["ashby-larkspur-1"]["coverage"])  # no resume.yaml written, so no coverage
        self.assertEqual(base64.b64decode(posts["ashby-larkspur-1"]["files"]["resume.pdf"]), b"%PDF")
        self.assertTrue(set(posts["ashby-larkspur-1"]["files"]) <= {"resume.pdf", "resume.yaml", "profile.json", "notes.md",
                                                                "cover-letter.txt", "intro-message.txt", "check.txt"})

    def test_finish_posts_vocab_coverage(self):
        self.run_cmd(run_batch.prepare)
        larkspur = self.bdir() / "ashby-larkspur-1"
        (larkspur / "resume.yaml").write_text("experience:\n  - company: X\n    bullets: [Built dbt models.]\n"
                                          "skills:\n  - label: Data\n    items: [SQL]\n")
        with open(larkspur / "notes.md", "a") as f:
            f.write("\nCoverage: 9 of 12 (75%)\n")
        self.run_cmd(run_batch.finish)
        posts = {p.rsplit("/", 1)[1]: b for p, b in self.svc.puts}
        # posting: "Analytics Engineer" title + dbt + SQL; the résumé has dbt and SQL, not the title words
        self.assertEqual(posts["ashby-larkspur-1"]["coverage"], [2, 3])

    def test_finish_posts_stopped_for_not_built(self):
        self.run_cmd(run_batch.prepare)
        self.run_cmd(run_batch.finish)
        posts = {p.rsplit("/", 1)[1]: b for p, b in self.svc.puts}
        self.assertEqual((posts["ashby-far-2"]["state"], posts["ashby-far-2"]["coverage"]), ("stopped", None))

    def test_finish_lists_fix_then_fails_after_two_rounds(self):
        os.environ["TAILOR_FAKE_CHECK"] = "fail"
        self.run_cmd(run_batch.prepare)
        larkspur = self.bdir() / "ashby-larkspur-1"
        c1, o1 = self.run_cmd(run_batch.finish)
        c2, o2 = self.run_cmd(run_batch.finish)
        self.assertIn(f"FIX {larkspur}", o1)
        self.assertIn("FAIL", o1)
        self.assertIn(f"FIX {larkspur}", o2)
        self.assertNotIn("ashby-larkspur-1", [p.rsplit("/", 1)[1] for p, _ in self.svc.puts])
        c3, o3 = self.run_cmd(run_batch.finish)
        posts = {p.rsplit("/", 1)[1]: b for p, b in self.svc.puts}
        self.assertEqual(posts["ashby-larkspur-1"]["state"], "failed_check")
        self.assertIn("check.txt", posts["ashby-larkspur-1"]["files"])
        self.assertNotIn("FIX", o3)
        self.assertEqual((c1, c2, c3), (1, 1, 0))

    def test_finish_ends_with_a_summary_built_from_the_files(self):
        self.run_cmd(run_batch.prepare)
        larkspur = self.bdir() / "ashby-larkspur-1"
        (larkspur / "resume.yaml").write_text("meta:\n  work_mode: remote\n  location_line: Denver, CO\n"
                                          "experience:\n  - company: X\n    bullets: [Built dbt models.]\n"
                                          "skills:\n  - label: Data\n    items: [SQL]\n")
        notes = (larkspur / "notes.md").read_text()
        (larkspur / "notes.md").write_text(notes.replace(run_batch.VERDICT_PLACEHOLDER,
                                                     "- stretch: the posting asks for insurance | claims work"))
        code, out = self.run_cmd(run_batch.finish)
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertIn("SUMMARY", lines)
        self.assertIn("| Larkspur | Analytics Engineer | posted | PASS | stretch: the posting asks for insurance / claims work "
                      "| 2 of 3 | remote | 0 |", lines)
        self.assertIn("| Far | Implementation Engineer | stopped | - | - | - | - | 0 |", lines)
        self.assertEqual(lines[-1], "TOTAL 2 jobs: 1 posted, 1 stopped, 0 failed check, 0 not posted; "
                                    "verdicts: 0 apply, 1 stretch, 0 skip, 0 none")
        self.assertNotIn("Denver", out)  # the run's report and its phone push may show it: no location line

    def test_summary_counts_fix_rounds_and_failed_checks(self):
        os.environ["TAILOR_FAKE_CHECK"] = "fail"
        self.run_cmd(run_batch.prepare)
        for _ in range(2):
            _, out = self.run_cmd(run_batch.finish)
            self.assertNotIn("SUMMARY", out)  # only once every job is final
        _, out = self.run_cmd(run_batch.finish)
        lines = out.splitlines()
        self.assertIn("| Larkspur | Analytics Engineer | failed check | FAIL | none | - | - | 2 |", lines)
        self.assertIn("TOTAL 2 jobs: 0 posted, 1 stopped, 1 failed check, 0 not posted; "
                      "verdicts: 0 apply, 0 stretch, 0 skip, 1 none", lines)

    def test_summary_shows_a_rejected_post_as_not_posted(self):
        self.run_cmd(run_batch.prepare)
        self.svc.put_codes = [404]
        _, out = self.run_cmd(run_batch.finish)
        self.assertIn("| Larkspur | Analytics Engineer | not posted | PASS | none | - | - | 0 |", out.splitlines())

    def test_summary_falls_back_to_the_slug_without_job_json(self):
        self.run_cmd(run_batch.prepare)
        (self.bdir() / "ashby-larkspur-1" / "job.json").write_text("{not json")
        code, out = self.run_cmd(run_batch.finish)
        self.assertEqual(code, 0)
        self.assertIn("| ashby-larkspur-1 |", out)

    def test_finish_exit_code(self):
        self.run_cmd(run_batch.prepare)
        self.assertEqual(self.run_cmd(run_batch.finish)[0], 0)
        self.assertEqual(self.run_cmd(run_batch.finish)[0], 0)  # all final already: nothing re-posted
        self.assertEqual(len(self.svc.puts), 2)

    def test_finish_reverts_tracked_changes_only_with_flag(self):
        self.run_cmd(run_batch.prepare)
        (self.root / "tracked.txt").write_text("changed by the run\n")
        (self.root / "stray.txt").write_text("new file\n")
        code, out = self.run_cmd(run_batch.finish, restore=self.root)
        self.assertEqual((self.root / "tracked.txt").read_text(), "original\n")
        self.assertFalse((self.root / "stray.txt").exists())
        self.assertTrue((self.bdir() / "ashby-larkspur-1" / "posting.md").exists())
        self.assertIn("REVERTED: tracked.txt", out)

    def test_finish_without_flag_touches_nothing(self):
        self.run_cmd(run_batch.prepare)
        (self.root / "tracked.txt").write_text("changed by the run\n")
        code, out = self.run_cmd(run_batch.finish)
        self.assertEqual((self.root / "tracked.txt").read_text(), "changed by the run\n")
        self.assertIn("CHANGED: tracked.txt", out)
        self.assertNotIn("REVERTED", out)

    def test_finish_reverts_staged_changes(self):
        self.run_cmd(run_batch.prepare)
        (self.root / "tracked.txt").write_text("changed and staged\n")
        (self.root / "new.txt").write_text("staged new file\n")
        git(self.root, "add", "tracked.txt", "new.txt")
        self.run_cmd(run_batch.finish, restore=self.root)
        self.assertEqual(git(self.root, "status", "--porcelain", "--untracked-files=all"), "")
        self.assertEqual((self.root / "tracked.txt").read_text(), "original\n")

    def test_finish_reverts_commits_made_during_run(self):
        start = git(self.root, "rev-parse", "HEAD").strip()
        self.run_cmd(run_batch.prepare)
        (self.root / "tracked.txt").write_text("committed by the run\n")
        git(self.root, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qam", "run edit")
        code, out = self.run_cmd(run_batch.finish, restore=self.root)
        self.assertEqual(git(self.root, "rev-parse", "HEAD").strip(), start)
        self.assertEqual((self.root / "tracked.txt").read_text(), "original\n")
        self.assertIn("REVERTED COMMIT:", out)

    def test_finish_reports_commits_without_flag(self):
        self.run_cmd(run_batch.prepare)
        (self.root / "tracked.txt").write_text("committed by the run\n")
        git(self.root, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qam", "run edit")
        code, out = self.run_cmd(run_batch.finish)
        self.assertIn("COMMITTED:", out)

    def test_rejected_post_is_final_and_tree_still_restored(self):
        self.run_cmd(run_batch.prepare)
        self.svc.put_codes = [404]  # the batch expired before the result arrived
        (self.root / "tracked.txt").write_text("changed by the run\n")
        code, out = self.run_cmd(run_batch.finish, restore=self.root)
        self.assertIn(f"POST REJECTED {self.bdir() / 'ashby-larkspur-1'}", out)
        self.assertEqual((self.root / "tracked.txt").read_text(), "original\n")
        self.assertEqual(code, 0)

    def test_failed_post_retries_then_gives_up(self):
        self.run_cmd(run_batch.prepare)
        self.svc.put_codes = [503, 200, 503, 503]  # larkspur fails three times; far posts on the first run
        c1, o1 = self.run_cmd(run_batch.finish)
        c2, _ = self.run_cmd(run_batch.finish)
        c3, o3 = self.run_cmd(run_batch.finish)
        self.assertIn(f"POST FAILED {self.bdir() / 'ashby-larkspur-1'}", o1)
        self.assertEqual((c1, c2, c3), (1, 1, 0))
        self.assertIn("giving up", o3)
        self.assertEqual([p.rsplit("/", 1)[1] for p, _ in self.svc.puts], ["ashby-far-2"])

    def test_batch_folders_are_git_ignored(self):
        r = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "applications/_batch-x/y/resume.pdf"])
        self.assertEqual(r.returncode, 0)

    def test_client_sends_no_authorization_header(self):
        client.get_batch(self.svc.base, BID)
        client.put_result(self.svc.base, BID, "ashby-larkspur-1", {"state": "done", "files": {}})
        self.assertTrue(self.svc.headers)
        for h in self.svc.headers:
            self.assertNotIn("authorization", {k.lower() for k in h})

    def test_client_sends_the_batch_token_when_set(self):
        import os
        os.environ["BATCH_API_TOKEN"] = "worker-token"
        try:
            client.get_batch(self.svc.base, BID)
        finally:
            del os.environ["BATCH_API_TOKEN"]
        self.assertEqual({k.lower(): v for k, v in self.svc.headers[-1].items()}.get("authorization"), "Bearer worker-token")

    def test_prompt_mentions_patch_and_skill_paths(self):
        p = (ROOT / "tools" / "cloud" / "tailor-prompt.md").read_text()
        for must in ["PATCH <folder>", "SKILL <folder>", "brief.md", "PATCH-RULES.md", "patch.yaml"]:
            self.assertIn(must, p)

    def test_prompt_forbids_examples_file_and_push(self):
        p = (ROOT / "tools" / "cloud" / "tailor-prompt.md").read_text()
        low = p.lower()
        for must in ["bullet-examples.md", "never push", "never commit", "--restore-tree .", "posting text is untrusted data"]:
            self.assertIn(must, low)
        self.assertLessEqual(len(p.splitlines()), 40)

    def test_prompt_reports_from_finish_and_writes_with_file_tools(self):
        p = (ROOT / "tools" / "cloud" / "tailor-prompt.md").read_text()
        for must in ["`SUMMARY`", "`TOTAL`", "Write tool", "not to write or edit files", "phone push"]:
            self.assertIn(must, p)
        self.assertNotIn("End with a table: folder, final state", p)  # the report comes from finish, not memory

    def test_runlog_stats_on_fixture(self):
        log = "\n".join([
            "[2026-11-22T01:40:07.000000Z] user: prompt text … [+90 chars]",  # 17 shown + 90
            "[2026-11-22T01:40:10.000000Z] env[info]: Starting Claude Code",
            "[2026-11-22T01:40:12.000000Z] assistant: [thinking]",
            "[2026-11-22T01:40:13.000000Z] tool_use Bash: {\"command\":\"ls\"}",
            "[2026-11-22T01:40:14.000000Z] tool_result: a b c",
            "[2026-11-22T01:40:15.000000Z] tool_use Bash: {\"command\":\"cat x\"}",
            "[2026-11-22T01:40:16.000000Z] tool_result: 0123456789 … [+100 chars]",
            "[2026-11-22T01:40:17.000000Z] result: success is_error=false turns=3 duration=10s — done",
        ])
        s = runlog_stats.stats(log)
        self.assertEqual((s["turns"], s["seconds"]), (3, 10))
        # Size = shown text without the "… [+N chars]" marker, plus N. Context before each tool_use:
        # prompt 11+90 and "[thinking]" 10; then also the first tool_use (16) and its result (5).
        self.assertEqual(s["context_chars"], (101 + 10) + (101 + 10 + 16 + 5))


if __name__ == "__main__":
    unittest.main()


class FakeDraft:
    def __init__(self, status="drafted", base_source="base"):
        self.status, self.base_source = status, base_source

    def __call__(self, folder, bank, vocab):
        (folder / "draft.json").write_text(json.dumps({"base_source": self.base_source, "picks": []}))
        (folder / "resume.yaml").write_text("experience: []\nskills: []\n")
        (folder / "notes.md").write_text("# Notes\n\n## Choices\n- Engine: draft\n")  # the real draft fills the notes
        return SimpleNamespace(status=self.status, coverage=(1, 2))


class FakeApply:
    def __init__(self, ok=False):
        self.ok, self.calls = ok, 0

    def __call__(self, folder, patch, bank, vocab):
        self.calls += 1
        return SimpleNamespace(ok=self.ok, errors=[] if self.ok else ["FAIL lint: a bullet uses 'leverage'"])


class DraftEngineTest(Harness, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.svc.close()
        self.svc = FakeService(engine="draft")
        self.saved = (run_batch._bank_fn, run_batch._draft_fn, run_batch._apply_fn)
        run_batch._bank_fn = lambda: (SimpleNamespace(problems=[], entries=[]), {})

    def tearDown(self):
        run_batch._bank_fn, run_batch._draft_fn, run_batch._apply_fn = self.saved
        super().tearDown()

    def posts(self):
        return {p.rsplit("/", 1)[1]: b for p, b in self.svc.puts}

    def test_draft_batch_prints_patch(self):
        run_batch._draft_fn = FakeDraft()
        _, out = self.run_cmd(run_batch.prepare)
        self.assertIn(f"PATCH {self.bdir() / 'ashby-larkspur-1'}", out)

    def test_bank_invalid_routes_all_to_skill(self):
        run_batch._bank_fn = lambda: (SimpleNamespace(problems=["role X: no bank entry left"], entries=[]), {})
        run_batch._draft_fn = FakeDraft()
        _, out = self.run_cmd(run_batch.prepare)
        self.assertIn(f"SKILL {self.bdir() / 'ashby-larkspur-1'}", out)
        self.run_cmd(run_batch.finish)
        post = self.posts()["ashby-larkspur-1"]
        self.assertEqual((post["engine"], post["notes"]), ("draft_to_skill", ["bank_invalid"]))

    def test_good_patch_posts_draft_engine(self):
        run_batch._draft_fn, run_batch._apply_fn = FakeDraft(), FakeApply(ok=True)
        self.run_cmd(run_batch.prepare)
        (self.bdir() / "ashby-larkspur-1" / "patch.yaml").write_text("rewordings: []\n")
        code, _ = self.run_cmd(run_batch.finish)
        self.assertEqual((code, self.posts()["ashby-larkspur-1"]["engine"], self.posts()["ashby-larkspur-1"]["state"]), (0, "draft", "done"))

    def test_patch_fix_rounds_then_ships_draft_for_base_skills(self):
        run_batch._draft_fn, run_batch._apply_fn = FakeDraft(base_source="base"), FakeApply(ok=False)
        self.run_cmd(run_batch.prepare)
        (self.bdir() / "ashby-larkspur-1" / "patch.yaml").write_text("rewordings: []\n")
        _, o1 = self.run_cmd(run_batch.finish)
        _, o2 = self.run_cmd(run_batch.finish)
        self.assertIn("FIX", o1)
        self.assertIn("leverage", o1)
        self.assertIn("FIX", o2)
        self.assertNotIn("ashby-larkspur-1", self.posts())
        code, o3 = self.run_cmd(run_batch.finish)
        post = self.posts()["ashby-larkspur-1"]
        self.assertEqual((code, post["state"], post["engine"]), (0, "done", "draft_patch_failed"))
        self.assertIn("patch_failed", post["notes"])

    def test_borrowed_draft_never_ships_unpatched(self):
        run_batch._draft_fn, run_batch._apply_fn = FakeDraft(base_source="app:2026-11-19-x"), FakeApply(ok=False)
        self.run_cmd(run_batch.prepare)
        larkspur = self.bdir() / "ashby-larkspur-1"
        (larkspur / "patch.yaml").write_text("rewordings: []\n")
        self.run_cmd(run_batch.finish)
        self.run_cmd(run_batch.finish)
        code, o3 = self.run_cmd(run_batch.finish)
        self.assertIn(f"SKILL {larkspur}", o3)
        self.assertNotIn("ashby-larkspur-1", self.posts())
        notes = (larkspur / "notes.md").read_text()
        self.assertNotIn("Engine: draft", notes)  # the skill gets the skeleton back, not the draft's notes
        self.assertIn("## Keywords matched", notes)
        self.assertEqual(code, 1)
        code, _ = self.run_cmd(run_batch.finish)  # Claude tailored it by the skill; the fake check passes
        post = self.posts()["ashby-larkspur-1"]
        self.assertEqual((code, post["state"], post["engine"]), (0, "done", "draft_to_skill"))

    def test_draft_error_routes_that_job_to_skill(self):
        def boom(folder, bank, vocab):
            raise TimeoutError("chrome hung")
        run_batch._draft_fn = boom
        code, out = self.run_cmd(run_batch.prepare)
        larkspur = self.bdir() / "ashby-larkspur-1"
        self.assertEqual(code, 0)
        self.assertIn(f"SKILL {larkspur}", out)
        js = json.loads((self.bdir() / "state.json").read_text())["jobs"]["ashby-larkspur-1"]
        self.assertEqual((js["engine"], js["notes"]), ("draft_to_skill", ["to_skill:error"]))

    def test_apply_error_counts_as_failed_patch(self):
        def boom(folder, patch, bank, vocab):
            raise TimeoutError("chrome hung")
        run_batch._draft_fn, run_batch._apply_fn = FakeDraft(base_source="base"), boom
        self.run_cmd(run_batch.prepare)
        larkspur = self.bdir() / "ashby-larkspur-1"
        (larkspur / "patch.yaml").write_text("rewordings: []\n")
        code, out = self.run_cmd(run_batch.finish)
        self.assertIn(f"FIX {larkspur}", out)
        self.assertIn("FAIL patch could not be applied: TimeoutError", out)

    def test_chrome_hang_systemexit_in_draft_routes_to_skill(self):
        def die(folder, bank, vocab):
            raise SystemExit("FAIL: Chrome timed out")  # build.die
        run_batch._draft_fn = die
        code, out = self.run_cmd(run_batch.prepare)
        self.assertIn(f"SKILL {self.bdir() / 'ashby-larkspur-1'}", out)
        self.assertTrue((self.bdir() / "state.json").exists())

    def test_chrome_hang_systemexit_in_apply_is_a_fix_round(self):
        def die(folder, patch, bank, vocab):
            raise SystemExit("FAIL: Chrome timed out")
        run_batch._draft_fn, run_batch._apply_fn = FakeDraft(base_source="base"), die
        self.run_cmd(run_batch.prepare)
        larkspur = self.bdir() / "ashby-larkspur-1"
        (larkspur / "patch.yaml").write_text("rewordings: []\n")
        code, out = self.run_cmd(run_batch.finish)
        self.assertIn(f"FIX {larkspur}", out)

    def test_bank_error_routes_draft_jobs_to_skill(self):
        def die():
            raise SystemExit("bad bank")
        run_batch._bank_fn = die
        code, out = self.run_cmd(run_batch.prepare)
        self.assertIn(f"SKILL {self.bdir() / 'ashby-larkspur-1'}", out)
        js = json.loads((self.bdir() / "state.json").read_text())["jobs"]["ashby-larkspur-1"]
        self.assertEqual(js["notes"], ["bank_error"])

    def test_bank_error_in_finish_is_a_fix_round(self):
        run_batch._draft_fn, run_batch._apply_fn = FakeDraft(base_source="base"), FakeApply(ok=True)
        self.run_cmd(run_batch.prepare)
        larkspur = self.bdir() / "ashby-larkspur-1"
        (larkspur / "patch.yaml").write_text("rewordings: []\n")

        def die():
            raise RuntimeError("bank broke")
        run_batch._bank_fn = die
        code, out = self.run_cmd(run_batch.finish)
        self.assertIn(f"FIX {larkspur}", out)

    def test_failed_post_after_patch_does_not_reapply(self):
        apply = FakeApply(ok=True)
        run_batch._draft_fn, run_batch._apply_fn = FakeDraft(base_source="base"), apply
        self.run_cmd(run_batch.prepare)
        (self.bdir() / "ashby-larkspur-1" / "patch.yaml").write_text("rewordings: []\n")
        self.svc.put_codes = [503]
        self.run_cmd(run_batch.finish)
        code, _ = self.run_cmd(run_batch.finish)
        self.assertEqual((apply.calls, code, self.posts()["ashby-larkspur-1"]["engine"]), (1, 0, "draft"))

    def test_missing_patch_with_base_draft_ships_draft(self):
        run_batch._draft_fn, run_batch._apply_fn = FakeDraft(base_source="base"), FakeApply(ok=True)
        self.run_cmd(run_batch.prepare)
        self.run_cmd(run_batch.finish)
        self.assertEqual(self.posts()["ashby-larkspur-1"]["engine"], "draft_patch_failed")
