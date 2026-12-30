"""What a posting asks applicants for reaches the writer, and what only the user can do reaches the watcher."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tailor"))
sys.path.insert(0, str(ROOT / "tools" / "render"))
import bank as bk  # noqa: E402
import draft  # noqa: E402
import keywords  # noqa: E402
import run_batch  # noqa: E402

BODY = """We build scheduling software.
Want to stand out? Email our founder at jobs@example.com with one idea.
Tell us your weekly availability.
Applicants with disabilities may request accommodation when applying.
You will write SQL."""


class AsksTest(unittest.TestCase):
    def test_standard_fields_are_left_out(self):
        qs = ["First Name *", "Email *", "Resume *", "LinkedIn Profile", "Gender", "Describe an integration you owned. *",
              "Will you now or later require sponsorship? *"]
        self.assertEqual(draft.written_questions(qs), ["Describe an integration you owned. *"])

    def test_lines_that_ask_for_something(self):
        found = draft.posting_asks(BODY)
        self.assertEqual(len(found), 2)
        self.assertIn("founder", found[0])
        self.assertIn("weekly availability", found[1])
        self.assertEqual(draft.asks_lines([], "You will write SQL."), [])

    def test_questions_sit_above_the_posting_text(self):
        job = {"title": "Engineer", "company": "Acme", "url": "https://x", "text": BODY, "published": None, "questions": ["Why us? *"]}
        md = run_batch.posting_md(job)
        self.assertIn("- Why us? *", md.split("## Posting text")[0])
        self.assertNotIn("Why us?", md.split("## Posting text")[1])

    def test_asks_come_from_the_patch_or_the_skills_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp)
            self.assertEqual(run_batch._asks(f), [])
            (f / "patch.yaml").write_text("asks: [video, nonsense]\n")
            (f / "asks.txt").write_text("extra_form\nvideo\n")
            self.assertEqual(run_batch._asks(f), ["video", "extra_form"])

    def test_every_extra_bullet_reaches_the_bank(self):
        import yaml
        bank = bk.build_bank(ROOT, keywords.load_vocab())
        have = {bk.norm(e.text) for e in bank.entries}
        for r in yaml.safe_load((ROOT / "profile" / "extra-bullets.yaml").read_text())["experience"]:
            for b in r["bullets"]:
                self.assertIn(bk.norm(b["text"]), have)


if __name__ == "__main__":
    unittest.main()
