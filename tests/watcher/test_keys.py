import unittest

from watcher.keys import SLUG_RE, key_slug


class KeySlugTest(unittest.TestCase):
    def test_slug_examples(self):
        self.assertEqual(key_slug("ashby:Larkspur:fecb-1"), "ashby-larkspur-fecb-1")
        self.assertEqual(key_slug("greenhouse:ferngate:123"), "greenhouse-ferngate-123")
        self.assertEqual(key_slug("lever:a b/c:..x"), "lever-a-b-c-..x")
        self.assertLessEqual(len(key_slug("ashby:" + "x" * 300 + ":1")), 120)
        for k in ["ashby:Larkspur:fecb-1", "greenhouse:ferngate:123", "ashby:" + "y" * 300 + ":2"]:
            self.assertRegex(key_slug(k), SLUG_RE)

    def test_slug_rejects_traversal(self):
        for bad in ["..", "a/b", "", "-a", ".hidden", "a" * 121]:
            self.assertIsNone(SLUG_RE.match(bad), bad)


if __name__ == "__main__":
    unittest.main()
