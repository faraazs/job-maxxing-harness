import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "bank"
sys.path.insert(0, str(ROOT / "tools" / "tailor"))
import bank as bk  # noqa: E402
import keywords as kw  # noqa: E402

VOCAB = kw.load_vocab()
ACME = {"company": "Acme", "title": "Implementation Engineer", "dates": "Jan 2024 – Present"}
OLD = {"company": "Oldco", "title": "Analyst", "dates": "Jan 2020 – Dec 2023"}


def doc(lane, acme_bullets, old_bullets=("Built Power BI dashboards for 12 regional managers.",), mode="job"):
    return {"meta": {"mode": mode, "lane": lane}, 
            "experience": [{**ACME, "bullets": list(acme_bullets)}, {**OLD, "bullets": list(old_bullets)}]}


class BankTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "profile").mkdir()
        shutil.copy(FIX / "master-mini.md", self.root / "profile" / "master-resume.md")
        (self.root / "resumes" / "base").mkdir(parents=True)
        (self.root / "applications").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, d):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True))

    def build(self, facts=None):
        return bk.build_bank(self.root, VOCAB, facts_path=facts)

    def test_dedup_counts_uses_and_merges_lanes(self):
        self.put("resumes/base/A-implementation.yaml", doc("A", ["Migrated 150 customer accounts to a new billing system."], mode="base"))
        self.put("applications/2026-01-01-x/resume.yaml", doc("C", ["Migrated 150 customer accounts to a new billing system"]))
        b = self.build()
        e = [x for x in b.entries if x.text.startswith("Migrated")]
        self.assertEqual(len(e), 1)
        self.assertEqual((e[0].lanes, e[0].uses, e[0].role), (frozenset({"A", "C"}), 2, ("Acme", "Implementation Engineer")))
        self.assertEqual(e[0].numbers, ("150",))
        self.assertEqual(b.problems, [])

    def test_keep_only_from_base_resumes(self):
        self.put("resumes/base/A-implementation.yaml",
                 doc("A", [{"text": "Migrated 150 customer accounts to a new billing system.", "keep": True}], mode="base"))
        self.put("applications/2026-01-01-x/resume.yaml",
                 doc("C", [{"text": "Trained support on the new flow.", "keep": True}]))  # one résumé's trim guard
        by_text = {e.text: e.keep for e in self.build().entries}
        self.assertTrue(by_text["Migrated 150 customer accounts to a new billing system."])
        self.assertFalse(by_text["Trained support on the new flow."])

    def edit_master(self, old, new):
        m = self.root / "profile" / "master-resume.md"
        m.write_text(m.read_text().replace(old, new))

    def test_claim_edited_out_of_master_is_dropped(self):
        self.put("resumes/base/A-implementation.yaml", doc("A", ["Trained support on the new flow."], mode="base"))
        self.edit_master("Trained support on the new flow.", "Ran the quarterly pricing review for finance.")
        b = self.build()
        self.assertFalse([e for e in b.entries if e.text.startswith("Trained")])
        self.assertTrue(any("wording no longer in the master" in d for d in b.dropped))

    def test_small_master_edit_keeps_the_bullet(self):
        # The floor catches a claim the user replaced, not a word they changed: that one still traces.
        self.put("resumes/base/A-implementation.yaml", doc("A", ["Trained support on the new flow."], mode="base"))
        self.edit_master("Trained support on the new flow.", "Trained support and sales on the new flow.")
        self.assertTrue([e for e in self.build().entries if e.text.startswith("Trained")])

    def test_retired_wordings_stay_out(self):
        (self.root / "profile" / "retired-wordings.yaml").write_text("patterns:\n  - '\\bgrowing team\\b'\n")
        self.put("resumes/base/A-implementation.yaml", doc("A", [
            "Trained support on the new flow.", "Trained support for a growing team."], mode="base"))
        b = self.build()
        texts = [e.text for e in b.entries]
        self.assertIn("Trained support on the new flow.", texts)
        self.assertFalse([t for t in texts if "growing team" in t])
        self.assertTrue(any("retired wording" in d for d in b.dropped))

    def test_base_bullet_lanes_override_the_file_lane(self):
        self.put("resumes/base/A-implementation.yaml", doc("A", [
            {"text": "Trained support on the new flow.", "lanes": ["B", "D"]}], mode="base"))
        e = next(x for x in self.build().entries if x.text == "Trained support on the new flow.")
        self.assertEqual(set(e.lanes), {"B", "D"})

    def test_real_bank_drops_nothing_today(self):
        b = bk.build_bank(ROOT, VOCAB)
        self.assertEqual([d for d in b.dropped if "wording" in d and "retired wording" not in d], [])

    def test_untraceable_number_dropped_and_counted(self):
        self.put("resumes/base/A-implementation.yaml", doc("A", ["Migrated 42 customer accounts.", "Trained support on the new flow."], mode="base"))
        b = self.build()
        self.assertFalse([x for x in b.entries if "42" in x.text])
        self.assertTrue(any("number 42 not in master" in d for d in b.dropped))

    def test_role_mismatch_dropped(self):
        d = doc("A", ["Trained support on the new flow."], mode="base")
        d["experience"].append({"company": "Ghostco", "title": "CEO", "dates": "2019", "bullets": ["Ran everything."]})
        self.put("resumes/base/A-implementation.yaml", d)
        b = self.build()
        self.assertFalse([x for x in b.entries if x.text == "Ran everything."])
        self.assertTrue(any("Ghostco" in d for d in b.dropped))

    def test_role_with_no_entries_is_a_problem(self):
        self.put("resumes/base/A-implementation.yaml", doc("A", ["Migrated 42 customer accounts."], mode="base"))
        b = self.build()
        self.assertTrue(any("Acme" in p for p in b.problems))

    def test_underscore_folders_ignored(self):
        self.put("resumes/base/A-implementation.yaml", doc("A", ["Trained support on the new flow."], mode="base"))
        self.put("applications/_spike-x/resume.yaml", doc("D", ["Cut onboarding time by 40% with SQL templates."]))
        self.assertFalse([x for x in self.build().entries if "40%" in x.text])

    def test_facts_yaml_adds_lanes_and_keep(self):
        self.put("resumes/base/A-implementation.yaml", doc("D", ["Migrated 150 customer accounts to a new billing system."], mode="base"))
        b = self.build(FIX / "facts-mini.yaml")
        e = next(x for x in b.entries if x.text.startswith("Migrated"))
        self.assertEqual((e.lanes, e.keep), (frozenset({"A", "C", "D"}), True))

    def test_short_tsenta_sentence_becomes_candidate(self):
        self.put("resumes/base/A-implementation.yaml", doc("A", ["Migrated 150 customer accounts to a new billing system."], mode="base"))
        b = self.build(FIX / "facts-mini.yaml")
        fact = [x for x in b.entries if x.source.startswith("fact:")]
        self.assertEqual([x.text for x in fact], ["Trained support on the new flow."])  # the 30+ word one is left out
        self.assertEqual(fact[0].source, "fact:acme-trained-support")

    def test_bank_never_writes_facts_yaml(self):
        self.put("resumes/base/A-implementation.yaml", doc("A", ["Trained support on the new flow."], mode="base"))
        copy = self.root / "facts.yaml"
        shutil.copy(FIX / "facts-mini.yaml", copy)
        before = (copy.read_bytes(), copy.stat().st_mtime_ns)
        self.build(copy)
        self.assertEqual((copy.read_bytes(), copy.stat().st_mtime_ns), before)

    def test_facts_yaml_ignored_when_stale(self):
        self.put("resumes/base/A-implementation.yaml", doc("D", ["Migrated 150 customer accounts to a new billing system."], mode="base"))
        stale = self.root / "facts.yaml"
        stale.write_text((FIX / "facts-mini.yaml").read_text().replace("sha: ", "sha: 0000"))
        b = self.build(stale)
        e = next(x for x in b.entries if x.text.startswith("Migrated"))
        self.assertEqual(e.lanes, frozenset({"D"}))
        self.assertIn("facts_stale", b.notes)

    def test_role_order_and_lines(self):
        self.put("resumes/base/A-implementation.yaml", doc("A", ["Trained support on the new flow."], mode="base"))
        b = self.build()
        self.assertEqual(b.role_order, [("Acme", "Implementation Engineer"), ("Oldco", "Analyst")])
        self.assertIn("SQL templates", b.role_lines[("Acme", "Implementation Engineer")])
        self.assertNotIn("Power BI", b.role_lines[("Acme", "Implementation Engineer")])

    def test_real_bank_builds_clean(self):
        if not (ROOT / "resumes" / "base").exists():
            self.skipTest("no base résumés")
        b = bk.build_bank(ROOT, VOCAB)
        print(f"\nreal bank: {len(b.entries)} entries, {len(b.dropped)} dropped, problems {b.problems}")
        self.assertEqual(b.problems, [])
        self.assertGreater(len(b.entries), 10)


if __name__ == "__main__":
    unittest.main()
