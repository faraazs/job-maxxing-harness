import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tailor"))
import keywords as kw  # noqa: E402

V = {"PostgreSQL": ["Postgres"], "SQL": [], "R": [], "Claude": [], "Claude Code": [], "integrations": ["integrating"],
     "_case_sensitive": ["Railway"], "Railway": []}


class KeywordsTest(unittest.TestCase):
    def test_synonym_maps_to_canonical(self):
        self.assertEqual(kw.extract("We use Postgres and PostgreSQL daily.", V).terms, ["PostgreSQL"])

    def test_word_boundaries(self):
        self.assertEqual(kw.extract("Store files in R2 buckets.", V).terms, [])
        self.assertEqual(kw.extract("Strong PostgreSQL skills.", V).terms, ["PostgreSQL"])
        self.assertEqual(kw.extract("Strong PostgreSQL and SQL skills.", V).terms, ["PostgreSQL", "SQL"])

    def test_longest_term_wins_and_plurals(self):
        self.assertEqual(kw.extract("Built with Claude Code and many integrations.", V).terms, ["Claude Code", "integrations"])
        self.assertEqual(kw.extract("Claude, then Claude Code.", V).terms, ["Claude", "Claude Code"])

    def test_case_sensitive_terms(self):
        self.assertEqual(kw.extract("Deployed on Railway.", V).terms, ["Railway"])
        self.assertEqual(kw.extract("Near the railway station.", V).terms, [])

    def test_first_seen_order(self):
        self.assertEqual(kw.extract("integrating SQL with Postgres; SQL again", V).terms, ["integrations", "SQL", "PostgreSQL"])

    def test_unknown_tool_tokens(self):
        k = kw.extract("We use ClickUp and dbt2 in Boston. We like Postgres. GitHub is fine.", V)
        self.assertEqual(sorted(k.unknown), ["ClickUp", "GitHub", "dbt2"])
        self.assertNotIn("Boston", k.unknown)
        self.assertNotIn("We", k.unknown)

    def test_company_and_not_tools_excluded_from_unknown(self):
        v = {**V, "_not_tools": ["B2B"]}
        k = kw.extract("DoorDash-style B2B growth at Keyward with KeyGraph.", v, exclude=["Keyward"])
        self.assertEqual(k.unknown, ["DoorDash", "KeyGraph"])

    def test_coverage_denominator_counts_unknown(self):
        post = kw.extract("Postgres, SQL, Claude and ClickUp.", V)
        self.assertEqual(kw.coverage(post, "I know PostgreSQL and Claude.", V), (2, 4))

    def test_vocab_covers_master_skills(self):
        vocab = kw.load_vocab()
        text = (ROOT / "profile" / "master-resume.md").read_text()
        sec = text.split("## Skills", 1)[1].split("\n## ", 1)[0]
        items = []
        for line in sec.splitlines():
            m = re.match(r"- \*\*[^*]+:\*\*\s*(.+)", line.strip())
            if m:
                items += [i.strip() for i in re.split(r",\s*(?![^()]*\))", m.group(1)) if i.strip()]
        self.assertGreater(len(items), 10)
        missing = [i for i in items if not kw.extract(i, vocab).terms]
        self.assertEqual(missing, [])

    def test_real_vocab_loads_and_has_no_duplicate_synonyms(self):
        vocab = kw.load_vocab()
        self.assertGreaterEqual(len([k for k in vocab if not k.startswith("_")]), 150)
        seen = {}
        for canon, syns in vocab.items():
            if canon.startswith("_"):
                continue
            for s in [canon] + syns:
                self.assertFalse(s.lower() in seen, f"{s} under both {seen.get(s.lower())} and {canon}")
                seen[s.lower()] = canon


if __name__ == "__main__":
    unittest.main()
