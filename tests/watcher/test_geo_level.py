import unittest

from watcher.geo import all_keys, best_key
from watcher.level import min_years, title_level

LAUNCH = ["remote", "nyc", "la"]


class GeoTest(unittest.TestCase):
    def test_mixed_offices(self):
        self.assertEqual(all_keys("New York | London | Remote - EMEA", ""), ["nyc"])

    def test_us_remote(self):
        self.assertEqual(all_keys("Remote - US", ""), ["remote"])
        self.assertEqual(all_keys("United States", "Remote"), ["remote"])

    def test_non_us_remote_is_not_remote(self):
        self.assertEqual(all_keys("London, UK", "Remote"), [])
        self.assertEqual(all_keys("Remote - Canada", ""), [])

    def test_best_key_rank(self):
        self.assertEqual(best_key("Los Angeles; Remote (US)", "", LAUNCH), "remote")
        self.assertEqual(best_key("San Francisco | New York | Los Angeles", "Hybrid", LAUNCH), "nyc")

    def test_disabled_city(self):
        self.assertIsNone(best_key("Austin, TX", "OnSite", LAUNCH))

    def test_home_in_person_needs_home_enabled(self):
        # 2026-11-24: the user doesn't want in-person work there; it counts only when enabled like any city
        self.assertIsNone(best_key("Denver, CO", "OnSite", ["remote"]))
        self.assertIsNone(best_key("Denver, CO", "Hybrid", LAUNCH))

    def test_remote_role_based_at_home_is_remote(self):
        self.assertEqual(best_key("Denver, CO", "Remote", ["remote"]), "remote")


class LevelTest(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(title_level("Staff Solutions Engineer"), "staff")
        self.assertEqual(title_level("Senior Staff Engineer"), "staff")
        self.assertEqual(title_level("Principal / Staff Engineer"), "staff+")
        self.assertEqual(title_level("Chief of Staff"), "staff+")
        self.assertEqual(title_level("Member of Technical Staff, Forward Deployed Engineer"), "mid")
        self.assertEqual(title_level("Head of Solutions"), "staff+")
        self.assertEqual(title_level("Sr. Analytics Engineer"), "senior")
        self.assertEqual(title_level("Senior Implementation Engineer"), "senior")
        self.assertEqual(title_level("Solutions Engineer II"), "mid")
        self.assertEqual(title_level("Associate Solutions Engineer"), "junior")

    def test_level_normalises_entities(self):
        self.assertEqual(title_level("Head&nbsp;of Professional Services"), "staff+")
        self.assertEqual(title_level("Sr.&amp;nbsp;Analytics Engineer"), "senior")

    def test_min_years(self):
        self.assertEqual(min_years("You have 5–10 years of experience in SaaS."), 5)
        self.assertEqual(min_years("3+ years of SQL and 7+ years of experience overall"), 7)
        self.assertIsNone(min_years("Founded 12 years ago. We value curiosity."))
        self.assertIsNone(min_years("No years phrase here."))


if __name__ == "__main__":
    unittest.main()
