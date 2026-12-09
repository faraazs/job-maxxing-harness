import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "render"))
import build  # noqa: E402

SPIKE = """experience:
  - company: Fernhill Software
    bullets:
      - Wrote AGENTS.md, the agents' operating policy: model routing, review gates, and sign-off before any production write.
      - text: Led a team of 3 on a pipeline.
        keep: true
      - Plain bullet.
"""


class RepairTest(unittest.TestCase):
    def test_unquoted_colon_bullet_repaired(self):
        doc = yaml.safe_load(SPIKE)
        msgs = build.repair_bullets(doc)
        self.assertEqual(doc["experience"][0]["bullets"][0],
                         "Wrote AGENTS.md, the agents' operating policy: model routing, review gates, and sign-off before any production write.")
        self.assertEqual(len(msgs), 1)
        self.assertIn("Fernhill Software", msgs[0])

    def test_keep_dict_untouched(self):
        doc = yaml.safe_load(SPIKE)
        build.repair_bullets(doc)
        self.assertEqual(doc["experience"][0]["bullets"][1], {"text": "Led a team of 3 on a pipeline.", "keep": True})
        self.assertEqual(doc["experience"][0]["bullets"][2], "Plain bullet.")

    def test_no_repairs_returns_empty(self):
        self.assertEqual(build.repair_bullets({"experience": [{"company": "x", "bullets": ["a", "b"]}]}), [])


if __name__ == "__main__":
    unittest.main()
