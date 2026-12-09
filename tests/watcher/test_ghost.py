import unittest

from watcher.ghost import GhostFeatures, ghost_score, hard_drop


def F(**kw):
    base = dict(age_days=1, first_seen_days=1, repost_count=0, n_locations=1, has_salary=True,
                transparency_or_remote=True, identical_open_reqs=1)
    base.update(kw)
    return GhostFeatures(**base)


class HardDropTest(unittest.TestCase):
    def test_talent_pool(self):
        self.assertEqual(hard_drop("Talent Community - Solutions Engineers", "", F()), "talent_pool")
        self.assertEqual(hard_drop("General Application", "", F()), "talent_pool")

    def test_not_open(self):
        self.assertEqual(hard_drop("Solutions Engineer", "This role is not currently open; we keep resumes.", F()), "not_open")
        self.assertEqual(hard_drop("Solutions Engineer", "Apply to be considered for upcoming roles.", F()), "not_open")

    def test_too_old(self):
        self.assertEqual(hard_drop("Solutions Engineer", "", F(age_days=61, first_seen_days=30)), "too_old")

    def test_too_old_exception(self):
        self.assertIsNone(hard_drop("Solutions Engineer", "", F(age_days=70, first_seen_days=2, repost_count=0)))
        self.assertEqual(hard_drop("Solutions Engineer", "", F(age_days=70, first_seen_days=2, repost_count=1)), "too_old")

    def test_fresh_kept(self):
        self.assertIsNone(hard_drop("Solutions Engineer", "Build demos for customers.", F()))


class ScoreTest(unittest.TestCase):
    def test_age(self):
        self.assertEqual([ghost_score(F(age_days=d)) for d in (35, 20, 5)], [25, 10, 0])

    def test_reposts(self):
        self.assertEqual([ghost_score(F(repost_count=n)) for n in (1, 3)], [25, 55])

    def test_locations(self):
        self.assertEqual([ghost_score(F(n_locations=n)) for n in (10, 9)], [20, 0])

    def test_no_salary(self):
        self.assertEqual(ghost_score(F(has_salary=False, transparency_or_remote=True)), 15)
        self.assertEqual(ghost_score(F(has_salary=False, transparency_or_remote=False)), 0)

    def test_identical_reqs(self):
        self.assertEqual([ghost_score(F(identical_open_reqs=n)) for n in (4, 3)], [10, 0])

    def test_score_sum(self):
        self.assertEqual(ghost_score(F(age_days=35, repost_count=1, has_salary=False, transparency_or_remote=True)), 65)


if __name__ == "__main__":
    unittest.main()
