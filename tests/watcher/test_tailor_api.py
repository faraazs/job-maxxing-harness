import base64
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path
from threading import Thread

from tests.watcher.test_main_api import CFG, NOW
from tests.watcher.test_tailor_queue import ENV, Post, add_kept
from watcher import db, tailor_queue as tq
from watcher.api import letter_for, make_server
from watcher.keys import key_slug

FULL, BATCH = "full-token", "batch-token"
b64 = lambda b: base64.b64encode(b).decode()


class TailorApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.files = root / "applications"
        path = root / "w.db"
        self.c = db.connect(str(path))
        db.init_schema(self.c)
        self.k1, self.k2 = add_kept(self.c, 1, rank=2.0), add_kept(self.c, 2, rank=1.0)
        self.c.execute("UPDATE posting_text SET questions=? WHERE key=?", (json.dumps(["First Name *", "Cover Letter *"]), self.k1))
        self.c.commit()
        tq.step(self.c, NOW, CFG, ENV, Post())
        self.bid = self.c.execute("SELECT id FROM batches").fetchone()[0]
        self.srv = make_server(str(path), FULL, 0, batch_token=BATCH, files_dir=str(self.files))
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.c.close()
        self.tmp.cleanup()

    def call(self, method, path, token=BATCH, obj=None):
        data = json.dumps(obj).encode() if obj is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def result(self, state="done", files=None, coverage=(17, 28)):
        return {"state": state, "coverage": list(coverage) if coverage else None, "notes": ["checked by hand"],
                "files": files or {"resume.pdf": b64(b"%PDF-1"), "notes.md": b64(b"# Notes\nCoverage: 17 of 28 (61%)\n\n## Fit verdict\n- apply: covers the must-haves.\n")}}

    def test_next_gives_a_worker_the_fired_batch(self):
        code, body = self.call("GET", "/v1/batches/next")
        self.assertEqual((code, json.loads(body)), (200, {"id": self.bid}))
        self.assertEqual(self.call("GET", "/v1/batches/next", token=None)[0], 401)

    def test_get_batch_returns_jobs_with_text_and_letter_decision(self):
        code, body = self.call("GET", f"/v1/batches/{self.bid}")
        self.assertEqual(code, 200)
        b = json.loads(body)
        self.assertEqual((b["id"], b["cover_letter_policy"]), (self.bid, "required_only"))
        jobs = {j["key"]: j for j in b["jobs"]}
        self.assertEqual(set(jobs), {self.k1, self.k2})
        j = jobs[self.k1]
        self.assertEqual(j["slug"], key_slug(self.k1))
        self.assertEqual((j["title"], j["lane"], j["loc_key"], j["workplace"]), ("Implementation Engineer", "A", "remote", "Remote"))
        self.assertIn("Build integrations", j["text"])
        self.assertEqual((j["questions"], j["letter"], jobs[self.k2]["letter"]), (["First Name *", "Cover Letter *"], True, False))
        self.assertEqual(j["comp"][0]["maxValue"], 150000)

    def test_a_job_with_no_pay_posted_carries_an_estimate_and_status_counts_it(self):
        from watcher import pay_estimate
        pay_estimate.clear_cache()
        self.c.execute("UPDATE postings SET comp = '[]' WHERE key = ?", (self.k2,))
        k2_company = self.c.execute("SELECT company_key FROM postings WHERE key = ?", (self.k2,)).fetchone()[0]
        self.c.execute("UPDATE postings SET company_key = ? WHERE key = ?", (k2_company, self.k1))
        self.c.commit()
        master = Path(self.tmp.name) / "master.md"
        master.write_text("- **Salary floor, for postings with no range:** $130K\n")
        self.srv.shutdown()
        self.srv.server_close()
        self.srv = make_server(str(Path(self.tmp.name) / "w.db"), FULL, 0, batch_token=BATCH, files_dir=str(self.files),
                               master_path=str(master))
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        jobs = {j["key"]: j for j in json.loads(self.call("GET", f"/v1/batches/{self.bid}")[1])["jobs"]}
        self.assertNotIn("pay_estimate", jobs[self.k1])  # its range is posted
        e = jobs[self.k2]["pay_estimate"]
        self.assertEqual((e["basis"], e["n"], e["answer"]), ("company", 1, 143000))  # k1, same lane and level
        self.c.execute("UPDATE postings SET company_key = 'other' WHERE key = ?", (self.k1,))
        self.c.commit()
        self.call("GET", f"/v1/batches/{self.bid}")  # fetched again: the row is replaced, not added
        rows = self.c.execute("SELECT key, basis FROM pay_estimates").fetchall()
        self.assertEqual([tuple(r) for r in rows], [(self.k2, "floor")])
        status = json.loads(self.call("GET", "/v1/status", token=FULL)[1])
        self.assertEqual(status["pay_estimates_24h"], {"floor": 1})  # counts only: no figures in status

    def test_estimates_are_all_made_before_any_row_is_written(self):
        # a lane's first estimate scans every posting in it; no write lock may be held while it runs
        from unittest import mock
        from watcher import api, pay_estimate
        pay_estimate.clear_cache()
        self.c.execute("UPDATE postings SET comp = '[]'")
        self.c.commit()
        seen, real = [], pay_estimate.estimate

        def spy(conn, job, floor):
            seen.append(conn.in_transaction)
            return real(conn, job, floor)
        with mock.patch.object(api.pay_estimate, "estimate", spy):
            b = api.batch_json(self.c, self.bid, "required_only", floor=130000)
        self.assertEqual(seen, [False, False])
        self.assertEqual(sum("pay_estimate" in j for j in b["jobs"]), 2)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM pay_estimates").fetchone()[0], 2)
        self.assertFalse(self.c.in_transaction)

    def test_unknown_batch_404(self):
        self.assertEqual(self.call("GET", "/v1/batches/b00000000000000ffff")[0], 404)

    def test_put_writes_files_and_fit(self):
        code, body = self.call("PUT", f"/v1/batches/{self.bid}/results/{key_slug(self.k1)}", obj=self.result())
        self.assertEqual(code, 200)
        out = json.loads(body)
        self.assertEqual(out, {"fit": 63, "would_apply": True})
        d = self.files / key_slug(self.k1)
        self.assertEqual((d / "resume.pdf").read_bytes(), b"%PDF-1")
        row = self.c.execute("SELECT state, fit, coverage_m, coverage_t, notes FROM tailor_jobs WHERE key=?", (self.k1,)).fetchone()
        self.assertEqual((row["state"], row["fit"], row["coverage_m"], row["coverage_t"]), ("done", 63, 17, 28))
        self.assertEqual(json.loads(row["notes"]), ["checked by hand"])

    def test_put_twice_replaces(self):
        url = f"/v1/batches/{self.bid}/results/{key_slug(self.k1)}"
        self.call("PUT", url, obj=self.result(files={"resume.pdf": b64(b"one"), "cover-letter.txt": b64(b"letter")}))
        code, _ = self.call("PUT", url, obj=self.result(state="failed_check", files={"check.txt": b64(b"FAIL x")}, coverage=None))
        self.assertEqual(code, 200)
        d = self.files / key_slug(self.k1)
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["check.txt"])
        row = self.c.execute("SELECT state, fit FROM tailor_jobs WHERE key=?", (self.k1,)).fetchone()
        self.assertEqual((row["state"], row["fit"]), ("failed_check", None))
        self.assertEqual([p.name for p in self.files.iterdir()], [key_slug(self.k1)])  # no temp dirs left behind

    def test_slug_not_in_batch_404_writes_nothing(self):
        code, _ = self.call("PUT", f"/v1/batches/{self.bid}/results/ashby-acme-999", obj=self.result())
        self.assertEqual(code, 404)
        self.assertFalse(self.files.exists() and any(self.files.iterdir()))

    def test_bad_filename_400(self):
        url = f"/v1/batches/{self.bid}/results/{key_slug(self.k1)}"
        for bad in ["../x", "run.sh", "resume.PDF"]:
            code, _ = self.call("PUT", url, obj=self.result(files={bad: b64(b"x")}))
            self.assertEqual(code, 400, bad)
        self.assertFalse(self.files.exists() and any(self.files.iterdir()))

    def test_bad_body_400(self):
        url = f"/v1/batches/{self.bid}/results/{key_slug(self.k1)}"
        for bad in [{"state": "sent", "files": {}}, {"state": "done", "files": {"resume.pdf": "%%%not-b64"}}]:
            self.assertEqual(self.call("PUT", url, obj=bad)[0], 400)

    def test_bad_slug_400(self):
        self.assertEqual(self.call("PUT", f"/v1/batches/{self.bid}/results/..", obj=self.result())[0], 400)
        self.assertEqual(self.call("PUT", f"/v1/batches/{self.bid}/results/A-B", obj=self.result())[0], 400)

    def test_batch_token_cannot_get_application_file(self):
        self.call("PUT", f"/v1/batches/{self.bid}/results/{key_slug(self.k1)}", obj=self.result())
        path = f"/v1/applications/{key_slug(self.k1)}/resume.pdf"
        self.assertEqual(self.call("GET", path, token=BATCH)[0], 401)
        self.assertEqual(self.call("GET", path, token=FULL), (200, b"%PDF-1"))
        self.assertEqual(self.call("GET", f"/v1/applications/{key_slug(self.k1)}/..%2Fw.db", token=FULL)[0], 400)

    def test_batch_complete_when_all_final(self):
        self.call("PUT", f"/v1/batches/{self.bid}/results/{key_slug(self.k1)}", obj=self.result())
        self.assertEqual(self.c.execute("SELECT state FROM batches").fetchone()[0], "fired")
        self.call("PUT", f"/v1/batches/{self.bid}/results/{key_slug(self.k2)}", obj=self.result(state="stopped", coverage=None))
        self.assertEqual(self.c.execute("SELECT state FROM batches").fetchone()[0], "complete")
        # the batcher may now fire again (after the gap)
        add_kept(self.c, 3)
        post = Post()
        tq.step(self.c, NOW + timedelta(minutes=11), CFG, ENV, post)
        self.assertEqual(len(post.calls), 1)

    def test_list_recent_applications_full_token_only(self):
        self.call("PUT", f"/v1/batches/{self.bid}/results/{key_slug(self.k1)}", obj=self.result())
        self.assertEqual(self.call("GET", "/v1/applications", token=BATCH)[0], 401)
        code, body = self.call("GET", "/v1/applications?hours=24", token=FULL)
        self.assertEqual(code, 200)
        rows = json.loads(body)
        self.assertEqual([(r["slug"], r["state"], r["fit"]) for r in rows], [(key_slug(self.k1), "done", 63)])
        self.assertEqual(sorted(rows[0]["files"]), ["notes.md", "resume.pdf"])

    def test_recent_applications_carry_the_batch_and_coverage(self):
        # A re-save (PUT to the row's batch) needs both, so the fit it recomputes matches the stored one.
        self.call("PUT", f"/v1/batches/{self.bid}/results/{key_slug(self.k1)}", obj=self.result())
        row = json.loads(self.call("GET", "/v1/applications?hours=24", token=FULL)[1])[0]
        self.assertEqual((row["batch_id"], row["coverage"], row["tailor_notes"]), (self.bid, [17, 28], ["checked by hand"]))

    def test_requeue_endpoint_full_token_only(self):
        s1, s2 = key_slug(self.k1), key_slug(self.k2)
        self.call("PUT", f"/v1/batches/{self.bid}/results/{s1}", obj=self.result())
        self.c.execute("INSERT INTO submissions (key, state, mode, decided_at) VALUES (?, 'dry_run', 'dry_run', ?)",
                       (self.k1, db.iso(NOW)))
        self.c.commit()
        body = {"slugs": [s1, s2, "ashby-nope-9"]}
        self.assertEqual(self.call("PUT", "/v1/submissions/requeue", token=BATCH, obj=body)[0], 401)
        code, out = self.call("PUT", "/v1/submissions/requeue", token=FULL, obj=body)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(out), {s1: "requeued", s2: "not_done", "ashby-nope-9": "unknown"})
        self.assertIsNone(self.c.execute("SELECT 1 FROM submissions WHERE key = ?", (self.k1,)).fetchone())
        self.assertEqual(self.call("PUT", "/v1/submissions/requeue", token=FULL, obj={"slugs": "x"})[0], 400)

    def test_pull_copies_files(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "tailor"))
        import pull
        self.call("PUT", f"/v1/batches/{self.bid}/results/{key_slug(self.k1)}", obj=self.result())
        dest = Path(self.tmp.name) / "pulled"
        got = pull.pull(self.base, FULL, dest)
        self.assertEqual(got, [key_slug(self.k1)])
        self.assertEqual((dest / key_slug(self.k1) / "resume.pdf").read_bytes(), b"%PDF-1")

    def test_letter_policy(self):
        self.assertTrue(letter_for(["Cover Letter *"], "required_only"))
        self.assertFalse(letter_for(["Cover Letter"], "required_only"))
        self.assertTrue(letter_for([], "always"))
        self.assertFalse(letter_for(["Cover Letter *"], "never"))
        # any_field: Tsenta writes its own letter into an optional field when we send none (2026-11-24)
        self.assertTrue(letter_for(["Cover Letter"], "any_field"))
        self.assertTrue(letter_for(["Cover Letter *"], "any_field"))
        self.assertFalse(letter_for(["First Name *", "Resume/CV *"], "any_field"))
        self.assertFalse(letter_for([], "any_field"))
        # any_or_unknown: a form nobody read may hold a letter field
        self.assertTrue(letter_for(["Cover Letter"], "any_or_unknown", "https://job-boards.greenhouse.io/acme/jobs/1"))
        self.assertFalse(letter_for(["First Name *"], "any_or_unknown", "https://job-boards.greenhouse.io/acme/jobs/1"))
        self.assertTrue(letter_for([], "any_or_unknown", "https://jobs.ashbyhq.com/acme/1"))
        self.assertTrue(letter_for([], "any_or_unknown"))
        self.assertFalse(letter_for([], "any_or_unknown", "https://jobs.lever.co/acme/1"))
        self.assertFalse(letter_for([], "any_or_unknown", "https://acme.wd1.myworkdayjobs.com/x/job/1"))


if __name__ == "__main__":
    unittest.main()
