import csv
import tempfile
import unittest
from pathlib import Path

from watcher import size
from watcher.watchlist import load_pool


class SizeTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "sizes.csv"
        with open(self.path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ats", "slug", "company", "size", "source"])
            w.writerow(["ashby", "Tiny", "Tiny", "small", "getro:x:head_count_2"])
            w.writerow(["lever", "bigco", "BigCo", "mid", "getro:x:head_count_4"])
            w.writerow(["lever", "odd", "Odd", "huge", "typo"])

    def tearDown(self):
        self.dir.cleanup()

    def test_known_size_wins(self):
        self.assertEqual(size.size_class("ashby", "tiny", 400, self.path), "small")
        self.assertEqual(size.size_class("lever", "bigco", 3, self.path), "mid")

    def test_open_jobs_fallback(self):
        f = lambda n: size.size_class("greenhouse", "nobody", n, self.path)
        self.assertEqual([f(0), f(20), f(21), f(149), f(150), f(None)], ["small", "small", "mid", "mid", "large", None])
        self.assertEqual(size.size_class("lever", "odd", 500, self.path), "large")  # a bad size value is ignored

    def test_missing_file(self):
        self.assertEqual(size.size_class("ashby", "tiny", 5, Path(self.dir.name) / "none.csv"), "small")

    def test_size_file_rows(self):
        known = size.known_sizes()
        self.assertEqual(known[("ashby", "1mind")], "small")
        self.assertTrue(set(known.values()) <= set(size.CLASSES))


if __name__ == "__main__":
    unittest.main()
