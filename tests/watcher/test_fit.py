import unittest
from datetime import datetime, timedelta, timezone

from watcher.fit import WOULD_APPLY, fit_score, lane_match, parse_coverage, posting_flags

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)

# The Coverage lines of the 10 dated applications (applications/2026-11-*/notes.md), copied as literals.
COVERAGE_LINES = [
    "Coverage: 21 of 35 (60%)",
    "Coverage: 20 of 28 (71%)",
    "Coverage: 19 of 34 (56%)",
    "Coverage: 16 of 34 (47%)",
    "Coverage: 15 of 39 (38%)",
    "Coverage: 22 of 41 (54%), not counting the two lane keywords (SSO, data migration) listed at the end of Keywords missed",
    "Coverage: 15 of 26 (58%)",
    "Coverage: 21 of 39 (54%)",
    "Coverage: 18 of 34 (53%)",
    "Coverage: 17 of 28 (61%). Unchanged after the page fill: the added bullets strengthen matched keywords.",
]


class FitTest(unittest.TestCase):
    def test_fit_table(self):
        self.assertEqual(fit_score(17, 28, "title", [], None), 63)
        self.assertEqual(fit_score(15, 39, "title", [], None), 47)
        self.assertEqual(fit_score(15, 39, "description", [], None), 37)
        self.assertEqual(fit_score(20, 28, "title", ["stale_60d"], "practical"), 65)
        self.assertEqual(fit_score(0, 0, "title", [], None), 20)
        self.assertEqual(fit_score(0, 10, "description", ["stale_60d", "algorithm_round"], None), 0)
        self.assertEqual(fit_score(40, 28, "title", [], "practical"), 100)

    def test_flags(self):
        self.assertEqual(posting_flags("Implementation Engineer", "Build things.", NOW - timedelta(days=61), NOW, "A"),
                         ["stale_60d"])
        self.assertEqual(posting_flags("Implementation Engineer", "Build things.", NOW - timedelta(days=59), NOW, "A"), [])
        self.assertEqual(posting_flags("Implementation Engineer", "Expect a LeetCode-style algorithm round.",
                                       NOW - timedelta(days=1), NOW, "A"), ["algorithm_round"])
        self.assertEqual(posting_flags("Implementation Engineer", "x", None, NOW, "A"), [])

    def test_lane_match(self):
        self.assertEqual(lane_match("Implementation Engineer", "", "A"), "title")
        self.assertEqual(lane_match("Forward Deployed Engineer", "", "A"), "description")
        self.assertEqual(lane_match("Operations Wizard", "", "A"), "description")

    def test_parse_coverage_real_lines(self):
        got = [parse_coverage("# Notes\n\n" + line + "\n") for line in COVERAGE_LINES]
        self.assertEqual(got, [(21, 35), (20, 28), (19, 34), (16, 34), (15, 39), (22, 41), (15, 26), (21, 39), (18, 34),
                               (17, 28)])
        self.assertIsNone(parse_coverage("no coverage here"))

    def test_sent_applications_clear_the_gate_on_title_match(self):
        for line in COVERAGE_LINES:
            m, t = parse_coverage(line)
            self.assertGreaterEqual(fit_score(m, t, "title", [], None), WOULD_APPLY, line)


if __name__ == "__main__":
    unittest.main()


class CalibrationTest(unittest.TestCase):
    def test_would_apply_calibrated(self):
        import sys
        from pathlib import Path
        import yaml
        root = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(root / "tools" / "tailor"))
        import run_batch
        folders = [f for f in sorted((root / "applications").glob("[0-9]*/")) if (f / "resume.yaml").exists()]
        if len(folders) < 10:
            self.skipTest("needs the 10 dated applications")
        fits = []
        for f in folders:
            m, t = run_batch.vocab_coverage(f)
            fits.append(fit_score(m, t, "title", [], None))
            print(f"{f.name[:44]:44} {m:>3}/{t:<3} fit {fits[-1]}")
        p10 = sorted(fits)[int(0.1 * (len(fits) - 1))]
        self.assertGreaterEqual(p10, WOULD_APPLY)
        self.assertEqual(WOULD_APPLY, p10 // 5 * 5)
