"""profile/role-bullets.yaml: a role's min goes on the page first and is trimmed last; its max is never passed."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tailor"))
sys.path.insert(0, str(ROOT / "tools" / "render"))
import build  # noqa: E402
import draft  # noqa: E402
import fill  # noqa: E402
from select_bullets import Pick  # noqa: E402

LEAD, SECOND, OTHER = ("Lead Co", "Engineer"), ("Second Co", "Founder"), ("Other Co", "Analyst")
LIMITS = {"Lead Co": (4, 4), "Second Co": (2, 3)}


def picks(tag, n, score):
    return [Pick(f"{tag}{i}", f"{tag} fact {i}", score - i / 10, i == 0) for i in range(n)]


def filled(limits, room):
    """Bullets per role after the fill, on a page that holds `room` bullets."""
    chosen, scores = draft.apply_role_bullets(
        [(LEAD, picks("lead", 6, 1)), (SECOND, picks("second", 6, 1)), (OTHER, picks("other", 6, 9))], limits)
    doc = {"experience": [{"company": r[0], "bullets": [p.text for p in ps if p.required],
                           "candidates": [p.text for p in ps if not p.required]} for r, ps in chosen]}
    out, _ = fill.fill(doc, lambda d: 1 if sum(len(r["bullets"]) for r in d["experience"]) <= room else 2, scores)
    return [len(r["bullets"]) for r in out["experience"]]


class RoleBulletsTest(unittest.TestCase):
    def test_min_goes_on_before_better_matching_roles(self):
        self.assertEqual(filled(LIMITS, 8), [4, 2, 2])

    def test_max_holds_when_there_is_room(self):
        self.assertEqual(filled(LIMITS, 50), [4, 3, 6])

    def test_first_listed_role_wins_a_short_page(self):
        self.assertEqual(filled(LIMITS, 6), [4, 1, 1])

    def test_no_settings_fill_by_score(self):
        self.assertEqual(filled({}, 8), [1, 1, 6])

    def test_trim_takes_a_role_below_its_min_last(self):
        doc = {"experience": [{"company": "Lead Co", "bullets": list("abcd")}, {"company": "Other Co", "bullets": list("xy")}]}
        self.assertEqual([build.trim_one(doc, LIMITS) for _ in range(3)], ["y", "d", "c"])

    def test_a_lane_can_have_its_own_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "role-bullets.yaml"
            f.write_text("roles:\n  - company: Fernhill Software\n    min: 3\n    max: 4\n    lanes:\n      B: {min: 6, max: 6}\n")
            got = [build.role_bullets(f, lane)["Fernhill Software"] for lane in ("B", "A", None)]
        self.assertEqual(got, [(6, 6), (3, 4), (3, 4)])

    def test_reads_the_file_and_works_without_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "role-bullets.yaml"
            self.assertEqual(build.role_bullets(p), {})
            p.write_text("roles:\n  - {company: Lead Co, min: 4, max: 4}\n  - {company: Second Co, min: 2}\n")
            self.assertEqual(build.role_bullets(p), {"Lead Co": (4, 4), "Second Co": (2, None)})


if __name__ == "__main__":
    unittest.main()
