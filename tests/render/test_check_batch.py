"""check.py in a batch folder: job.json (written by run_batch prepare) is the one source for salary, location
and whether the form needs a letter; salary figures are redacted in run output, never dropped."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "render"))
import check  # noqa: E402

HOURLY_THEN_SALARY = ("# Analytics Engineer\n\n- **Company:** Larkspur\n- **Location:** Remote (Canada) or New York, NY\n"
                      "- **Workplace type:** Hybrid\n\n## Posting text\n\nInterns earn $45 - $60 per hour. "
                      "Full time: $120,000 - $150,000.\n")


class BatchFolderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        (self.folder / "posting.md").write_text(HOURLY_THEN_SALARY)

    def tearDown(self):
        self.tmp.cleanup()

    def job(self, **kw):
        (self.folder / "job.json").write_text(json.dumps({"salary_max": 150000, "no_posted_range": False,
                                                           "location_line": "New York, NY (relocating)", "letter": False, **kw}))

    def test_salary_comes_from_job_json(self):
        self.job()
        self.assertEqual(check.expected_salary(self.folder, HOURLY_THEN_SALARY), 150000)

    def test_no_posted_range_in_job_json_means_none(self):
        self.job(salary_max=None, no_posted_range=True)
        self.assertIsNone(check.expected_salary(self.folder, HOURLY_THEN_SALARY))

    def test_an_estimated_salary_is_labelled_as_an_estimate(self):
        self.job(salary_max=150000, no_posted_range=True, salary_estimate="market")
        self.assertEqual(check.expected_salary(self.folder, HOURLY_THEN_SALARY), 150000)
        self.assertEqual(check.salary_label(self.folder),
                         "expectedAnnualSalary = estimate for a posting with no range (job.json salary_max, market)")
        self.job()
        self.assertEqual(check.salary_label(self.folder), "expectedAnnualSalary = posting max (job.json salary_max)")
        (self.folder / "job.json").unlink()
        self.assertEqual(check.salary_label(self.folder), "expectedAnnualSalary = posting max (posting.md)")

    def test_folder_without_job_json_keeps_posting_rule(self):
        self.assertEqual(check.expected_salary(self.folder, HOURLY_THEN_SALARY), check.posting_max(HOURLY_THEN_SALARY))

    def test_folder_without_job_json_takes_the_bonus_off_a_total_pay_range(self):
        md = ("# Seller\n\n## Posting text\n\nCompensation is $200,000 - $220,000 OTE (on-target earnings, base plus "
              "variable).\n")
        (self.folder / "posting.md").write_text(md)
        self.assertEqual(check.expected_salary(self.folder, md), 200000)

    def test_location_comes_from_job_json(self):
        self.job()
        self.assertEqual(check.expected_location(self.folder), "New York, NY (relocating)")

    def test_letter_required_by_job_json(self):
        self.job(letter=True)
        self.assertTrue(check.letter_missing(self.folder, ""))
        self.assertFalse(check.letter_missing(self.folder, "Dear team, ..."))
        self.job(letter=False)
        self.assertFalse(check.letter_missing(self.folder, ""))

    def test_letter_gap_admissions_are_found(self):
        # Both went into real letters (one sent) before this check existed.
        self.assertTrue(check.gap_admissions("Thanks. I haven't used dbt or BigQuery in production, and I'd like to hear more."))
        self.assertTrue(check.gap_admissions("I haven’t worked with PKI or certificate lifecycle management directly."))
        self.assertTrue(check.gap_admissions("I'm new to Kubernetes, but I learn fast."))
        self.assertTrue(check.gap_admissions("I don't have direct experience with HPC."))
        self.assertTrue(check.gap_admissions("I haven't yet used Terraform."))
        self.assertTrue(check.gap_admissions("I have not directly worked with PKI."))

    def test_letter_without_gap_admissions_passes(self):
        letter = ("At Tidewater Labs I retired about 150 custom reports into one global report library. "
                  "I never let a report ship without a test, and I've worked with the CTO on every view. "
                  "Discovery calls with customers are where I start.")
        self.assertEqual(check.gap_admissions(letter), [])

    def test_letter_must_name_its_employer(self):
        # A batch writes several letters in one session; one that names another job's company must not ship.
        letter = "Dear Brightloom team,\n\nAt Tidewater Labs I worked with the CTO.\n\nThank you,\nSam Doe"
        self.assertTrue(check.company_named(letter, "Brightloom"))
        self.assertTrue(check.company_named(letter, "Brightloom, Inc."))
        self.assertTrue(check.company_named("Dear Quillmate team,", "Quillmate Technologies"))
        self.assertFalse(check.company_named(letter, "Orchardly"))
        self.assertFalse(check.company_named("Dear Brightloomscope team,", "Brightloom"))

    def test_letter_is_signed_with_the_profile_name(self):
        base = {"personalInformation": {"firstName": "Sam", "lastName": "Doe"}}
        self.assertTrue(check.signed("Dear Brightloom team,\n\nBody.\n\nThank you,\nSam Doe\n", base))
        self.assertFalse(check.signed("Dear Brightloom team,\n\nBody.\n\nThank you,\nSam", base))
        self.assertFalse(check.signed("Dear Brightloom team,\n\nBody.\n\nBest,\nThe Candidate", base))

    def test_tool_named_as_own_work_is_a_claim_but_their_stack_is_not(self):
        hits = [("HubSpot", "…")]
        theirs = "Ferngate keeps HubSpot and Asana pointing at the same records. At Fernhill Software, I set up a shared codebase."
        self.assertEqual(check.tool_claims(theirs, hits), [])
        mine = "At Tidewater Labs I built the reporting views in HubSpot."
        self.assertEqual([d for d, _ in check.tool_claims(mine, hits)], ["HubSpot"])

    def test_clean_output_redacts_salary_figures_but_keeps_the_line(self):
        out = "PASS one page — 1\nFAIL expectedAnnualSalary = posting max — '55' vs 150000\nRESULT: FAIL (1 fail, 0 warn)"
        clean = check.clean_output(out)
        line = next(l for l in clean.splitlines() if "expectedAnnualSalary" in l)
        self.assertTrue(line.startswith("FAIL"))
        self.assertNotRegex(line, r"\d")
        self.assertIn("RESULT: FAIL", clean)


if __name__ == "__main__":
    unittest.main()


class SkipLetterFlagTest(unittest.TestCase):
    def test_skip_letter_flag(self):
        import os, shutil, subprocess
        src = ROOT / "applications" / "2026-11-21-ferngate-gtm-systems-engineer"
        if not src.exists():
            self.skipTest("needs the Ferngate application folder")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "app"
            shutil.copytree(src, folder)
            (folder / "cover-letter.txt").unlink(missing_ok=True)
            (folder / "job.json").write_text(json.dumps({"letter": True, "location_line": None}))
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "tools" / "render" / "check.py"), str(folder), *a],
                                            capture_output=True, text=True).stdout
            self.assertIn("cover letter required", run())
            skipped = run("--skip-letter")
            self.assertIn("RESULT:", skipped)  # it ran the checks, not the usage text
            self.assertNotIn("cover letter required", skipped)


class RunCheckFilterTest(unittest.TestCase):
    """Both callers of check.py keep the salary FAIL line, redacted, so a fix round can see it."""
    OUT = "FAIL expectedAnnualSalary = posting max (job.json salary_max) — '55' vs 150000\nRESULT: FAIL (1 fail, 0 warn)\n"

    def fake_run(self, cmd, **kw):
        from types import SimpleNamespace
        return SimpleNamespace(returncode=0, stdout=self.OUT if "check.py" in cmd[1] else "", stderr="")

    def check_caller(self, mod):
        import os
        from unittest import mock
        os.environ.pop("TAILOR_FAKE_CHECK", None)
        with mock.patch.object(mod.subprocess, "run", self.fake_run):
            ok, out = mod._run_check(Path("/nonexistent"))
        self.assertFalse(ok)
        line = next(l for l in out.splitlines() if "expectedAnnualSalary" in l)
        self.assertTrue(line.startswith("FAIL"))
        self.assertNotRegex(line, r"\d")

    def test_run_batch_keeps_redacted_salary_line(self):
        sys.path.insert(0, str(ROOT / "tools" / "tailor"))
        import run_batch
        self.check_caller(run_batch)

    def test_draft_keeps_redacted_salary_line(self):
        sys.path.insert(0, str(ROOT / "tools" / "tailor"))
        import draft
        self.check_caller(draft)
