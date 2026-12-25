import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "render"))
import build  # noqa: E402
import fill  # noqa: E402


def doc(cands=((), ())):
    return {"experience": [
        {"company": "New", "title": "T", "dates": "2026", "bullets": ["n1", "n2"], "candidates": list(cands[0])},
        {"company": "Old", "title": "T", "dates": "2020", "bullets": ["o1"], "candidates": list(cands[1])},
    ]}


class Pages:
    """1 page while the total bullet count is at most n; counts calls."""
    def __init__(self, n):
        self.n, self.calls = n, 0

    def __call__(self, d):
        self.calls += 1
        return 1 if sum(len(r["bullets"]) for r in d["experience"]) <= self.n else 2


def bullets(d):
    return [r["bullets"] for r in d["experience"]]


class FillTest(unittest.TestCase):
    def test_zero_candidates(self):
        d = doc()
        out, left = fill.fill(d, Pages(10))
        self.assertEqual((bullets(out), left), ([["n1", "n2"], ["o1"]], []))
        self.assertTrue(all("candidates" not in r for r in out["experience"]))

    def test_all_fit(self):
        out, left = fill.fill(doc((["a", "b"], ["c"])), Pages(10))
        self.assertEqual((bullets(out), left), ([["n1", "n2", "a", "b"], ["o1", "c"]], []))

    def test_stops_before_overflow(self):
        out, left = fill.fill(doc((["a", "b", "c", "d"], ["e"])), Pages(3 + 3))
        self.assertEqual(bullets(out), [["n1", "n2", "a", "b", "c"], ["o1"]])
        self.assertEqual(left, ["d", "e"])

    def test_order_role_then_rank(self):
        out, left = fill.fill(doc((["a1", "a2"], ["b1", "b2"])), Pages(3 + 3))
        self.assertEqual(bullets(out), [["n1", "n2", "a1", "a2"], ["o1", "b1"]])
        self.assertEqual(left, ["b2"])

    def test_scores_rank_across_roles(self):
        d = doc((["a1", "a2"], ["b1", "b2"]))
        out, left = fill.fill(d, Pages(3 + 2), scores={"a1": 5, "a2": 1, "b1": 4, "b2": 2})
        self.assertEqual(bullets(out), [["n1", "n2", "a1"], ["o1", "b1"]])

    def test_required_already_overflow_adds_none(self):
        out, left = fill.fill(doc((["a"], ["b"])), lambda d: 2)
        self.assertEqual((bullets(out), left), ([["n1", "n2"], ["o1"]], ["a", "b"]))

    def test_search_is_logarithmic(self):
        p = Pages(3 + 33)
        out, left = fill.fill(doc(([f"x{i}" for i in range(40)], [])), p)
        self.assertEqual((len(out["experience"][0]["bullets"]), len(left)), (2 + 33, 7))
        self.assertLessEqual(p.calls, 12)

    def test_input_not_mutated(self):
        d = doc((["a"], []))
        before = copy.deepcopy(d)
        fill.fill(d, Pages(10))
        self.assertEqual(d, before)

    def test_validate_rejects_candidates_in_base_mode(self):
        d = {"location_line": "x", "skills": [{"label": "a", "items": ["b"]}],
             "education": [{"school": "u"}], **doc((["a"], []))}
        with self.assertRaises(SystemExit):
            build.validate(d, job_mode=False)


if __name__ == "__main__":
    unittest.main()
