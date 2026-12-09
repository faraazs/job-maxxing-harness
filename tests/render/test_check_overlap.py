import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "render"))
import check  # noqa: E402

OWN = ("We Rebuilt the onboarding flow for every new customer account in under two weeks, "
       "then trained the support team on it.")
EXAMPLES = ("Example bullet: rebuilt the onboarding flow for every new customer account in under two weeks.\n"
            "A secret example line that must never be printed anywhere at all by the checker.\n")
MASTER = "Trained the support team on the new flow."


class OverlapTest(unittest.TestCase):
    def test_overlap_quotes_own_text_only(self):
        runs = check.overlap_runs(OWN, EXAMPLES, MASTER)
        self.assertTrue(runs)
        for r in runs:
            self.assertIn(r, OWN)
        self.assertEqual(runs, ["Rebuilt the onboarding flow for every new customer account in under two weeks"])

    def test_overlap_ignores_runs_also_in_master(self):
        master = "Rebuilt the onboarding flow for every new customer account in under two weeks."
        self.assertEqual(check.overlap_runs(OWN, EXAMPLES, master), [])

    def test_no_overlap(self):
        self.assertEqual(check.overlap_runs("Short text here.", EXAMPLES, MASTER), [])

    def test_overlap_ignores_a_cut_down_master_line(self):
        # The 2026-11-23 Clera run: the tailor cut "for the store's codebase. A" and the run then matched the examples
        master = ("- Built and run a multi-agent software delivery system on Claude Code for the store's codebase. "
                  "A planning session splits the work, implementer agents build in separate git worktrees.\n"
                  "- Wrote the operating policy for the agents.\n")
        examples = "Sample: a multi-agent software delivery system on Claude Code: a planning session splits the work, implementer agents.\n"
        own = ("Built and run a multi-agent software delivery system on Claude Code: a planning session splits the work, "
               "implementer agents build in separate git worktrees.")
        self.assertEqual(check.overlap_runs(own, examples, master), [])

    def test_overlap_flags_words_added_to_a_master_line(self):
        master = "- Wrote the operating policy for the agents (AGENTS.md): model routing, review gates and guardrails.\n"
        examples = "Sample: the agent policy (AGENTS.md), covering model routing, review gates and guardrails for the team.\n"
        own = "Wrote the operating policy for the agents (AGENTS.md), covering model routing, review gates and guardrails."
        self.assertEqual(check.overlap_runs(own, examples, master),
                         ["AGENTS.md), covering model routing, review gates and guardrails"])

    def test_overlap_flags_a_run_spread_thin_over_a_master_line(self):
        master = "- Led the rollout and then, after nine months of slow and careful planning with every team, trained the support staff.\n"
        examples = "Sample: led the rollout and trained the support staff in a week.\n"
        own = "Led the rollout and trained the support staff on it."
        self.assertEqual(check.overlap_runs(own, examples, master), ["Led the rollout and trained the support staff"])

    def test_overlap_cut_must_stay_inside_one_master_line(self):
        master = "- Led the rollout and the launch.\n- Trained the support staff on it.\n"
        examples = "Sample: led the rollout and trained the support staff in a week.\n"
        own = "Led the rollout and trained the support staff on it."
        self.assertEqual(check.overlap_runs(own, examples, master), ["Led the rollout and trained the support staff"])

    @unittest.skipUnless(shutil.which("pdfinfo"), "needs pdfinfo")
    def test_check_prints_runs_not_examples(self):
        src = ROOT / "applications" / "2026-11-21-ferngate-gtm-systems-engineer"
        if not src.exists():
            self.skipTest("needs the Ferngate application folder")
        import yaml
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "app"
            shutil.copytree(src, folder)
            doc = yaml.safe_load((folder / "resume.yaml").read_text())
            first = doc["experience"][0]["bullets"][0]
            words = " ".join((first["text"] if isinstance(first, dict) else str(first)).split()).split()
            copied = " ".join(words[:12])
            ex = Path(tmp) / "examples.md"
            ex.write_text(f"Sample: {copied}\nA secret example line that must never be printed anywhere at all by the checker.\n")
            out = subprocess.run([sys.executable, str(ROOT / "tools" / "render" / "check.py"), str(folder)],
                                 capture_output=True, text=True, env={**os.environ, "CHECK_EXAMPLES_PATH": str(ex)}).stdout
        line = next(l for l in out.splitlines() if "bullet-examples.md" in l)
        self.assertIn("FAIL", line)
        self.assertIn(" ".join(words[:8]).rstrip(",.;:"), line)
        self.assertNotIn("secret example line", out)
        self.assertNotIn("Sample:", out)


if __name__ == "__main__":
    unittest.main()
