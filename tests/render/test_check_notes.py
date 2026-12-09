"""check_notes and the fit verdict: the tailor must fill the section the skeleton gives it."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "render"))
import check  # noqa: E402

BODY = ("# Notes: Reltio, Technical Consultant\n\n{verdict}## Choices\n- Lane: A\n\n## Keywords matched\n\n## Keywords missed\n\n"
        "## Tool swaps\n\n## Numbers used\n\n## Check before sending\n- Years asked: 5\n\nCoverage: 13 of 23 (57%)\n")


class FitVerdictCheckTest(unittest.TestCase):
    def statuses(self, verdict):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "notes.md"
            p.write_text(BODY.format(verdict=verdict))
            check.results.clear()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                check.check_notes(p, base_mode=False)
            return list(check.results), out.getvalue()

    def test_a_filled_verdict_passes(self):
        for v in ["## Fit verdict\n- stretch: no MDM facts in the master.\n\n", "## Fit verdict\nApply: covers the must-haves.\n\n"]:
            with self.subTest(v=v):
                self.assertNotIn("FAIL", self.statuses(v)[0])

    def test_the_skeleton_placeholder_fails(self):
        res, out = self.statuses("## Fit verdict\n- (apply, stretch or skip, then the reason)\n\n")
        self.assertIn("FAIL", res)
        self.assertIn("fit verdict", out)

    def test_notes_without_the_section_are_not_checked_for_it(self):
        # Draft notes before the patch, and older folders, have no verdict section; check.py doesn't ask for one
        # (the service holds a row without a verdict).
        res, out = self.statuses("")
        self.assertNotIn("FAIL", res)
        self.assertNotIn("fit verdict", out)


if __name__ == "__main__":
    unittest.main()
