import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tailor"))
import bank as bk  # noqa: E402
import keywords as kw  # noqa: E402
from tests.tailor.test_draft import chrome_ok, fake_build, fake_pages, make_folder  # noqa: E402

VOCAB = kw.load_vocab()
OK = lambda f: (True, "RESULT: PASS")
WORDS = lambda n: " ".join(["Implementation"] + ["work"] * (n - 1))
VERDICT = "apply: implementation and integration work the bullets on the page cover."


class ApplyPatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import apply_patch
        import draft
        cls.ap, cls.draft = apply_patch, draft
        cls.bank = bk.build_bank(ROOT, VOCAB)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = make_folder(self.tmp.name, "larkspur")
        self.draft.draft(self.folder, self.bank, VOCAB, pages=fake_pages(14), build=fake_build, run_check=OK)
        self.dj = json.loads((self.folder / "draft.json").read_text())
        self.on_page = [p for p in self.dj["picks"] if p["filled"]]

    def tearDown(self):
        self.tmp.cleanup()

    def apply(self, patch, pages=None, check_ok=True, verdict=VERDICT):
        patch = {**patch, "verdict": verdict} if verdict is not None and "verdict" not in patch else patch
        return self.ap.apply_patch(self.folder, patch, self.bank, VOCAB, pages=pages or fake_pages(14), build=fake_build,
                                   run_check=lambda f: (check_ok, "RESULT: PASS" if check_ok else "FAIL lint: x\nRESULT: FAIL"))

    def test_the_refill_keeps_the_drafts_order(self):
        """2026-12-29: the refill had no scores, so the newest roles' weaker bullets pushed out better matches."""
        before = {p["entry_id"] for p in self.on_page}
        for patch in ({}, {"rewordings": [{"id": self.on_page[-1]["entry_id"], "text": self.on_page[-1]["text"]}]}):
            r = self.apply(patch)
            self.assertTrue(r.ok, r.errors)
            after = {p["entry_id"] for p in json.loads((self.folder / "draft.json").read_text())["picks"] if p["filled"]}
            self.assertEqual(after, before)

    def test_asks_are_known_kinds_and_land_in_the_notes(self):
        self.assertFalse(self.apply({"asks": ["call_them"]}).ok)
        self.assertTrue(self.apply({"asks": ["extra_form"]}).ok)
        self.assertIn("- Left for the user: The posting asks applicants to fill in a second form.", (self.folder / "notes.md").read_text())

    def test_missing_verdict_rejected(self):
        r = self.apply({}, verdict=None)
        self.assertFalse(r.ok)
        self.assertTrue(any(e.startswith("verdict:") for e in r.errors), r.errors)

    def test_verdict_must_open_with_apply_stretch_or_skip_and_a_reason(self):
        for bad in ("maybe: unsure", "apply", "stretch:", "the role fits"):
            r = self.apply({}, verdict=bad)
            self.assertFalse(r.ok, bad)
            self.assertTrue(any(e.startswith("verdict:") for e in r.errors), (bad, r.errors))

    def test_verdict_goes_into_notes_where_the_service_reads_it(self):
        from watcher.fit import parse_verdict, verdict_line
        line = "stretch: the posting requires EHR integration experience, and no fact names it."
        r = self.apply({"verdict": line})
        self.assertTrue(r.ok, r.errors)
        notes = (self.folder / "notes.md").read_text()
        self.assertEqual(parse_verdict(notes), "stretch")
        self.assertEqual(verdict_line(notes), line)
        self.assertEqual(notes.count("## Fit verdict"), 1)
        self.assertTrue(notes.startswith("# Notes: "))

    def test_the_rules_example_parses_and_its_verdict_validates(self):
        # A plain `verdict: apply: …` is not valid YAML (colon-space), so the rules show the block form.
        rules = (ROOT / "tools" / "tailor" / "PATCH-RULES.md").read_text()
        self.assertRegex(rules, r"\nverdict: >-[ #\n]")  # the block form holds any reason text: colons, quotes
        example = yaml.safe_load(rules.split("```yaml\n", 1)[1].split("```", 1)[0])
        self.assertTrue(self.ap.VERDICT.match(self.ap._verdict(example)), example.get("verdict"))
        with self.assertRaises(yaml.YAMLError):
            yaml.safe_load("verdict: apply: covers the work\n")

    def test_failed_patch_leaves_no_verdict_behind(self):
        r = self.apply({"verdict": "apply: integration work the bullets cover."}, check_ok=False)
        self.assertFalse(r.ok)
        self.assertNotIn("## Fit verdict", (self.folder / "notes.md").read_text())

    def entry(self, pick):
        return next(e for e in self.bank.entries if e.id == pick["entry_id"])

    def test_unselected_id_rejected(self):
        r = self.apply({"rewordings": [{"id": "b0000000000", "text": "x"}]})
        self.assertFalse(r.ok)
        self.assertTrue(any("not on the page" in e for e in r.errors))

    def test_more_than_four_rewordings_rejected(self):
        rw = [{"id": p["entry_id"], "text": p["text"]} for p in self.on_page[:5]]
        self.assertGreaterEqual(len(rw), 5)
        r = self.apply({"rewordings": rw})
        self.assertFalse(r.ok)
        self.assertTrue(any("at most 4" in e for e in r.errors))

    def test_new_number_rejected(self):
        p = next(p for p in self.on_page if self.entry(p).numbers)
        r = self.apply({"rewordings": [{"id": p["entry_id"], "text": p["text"] + " for 250 clients"}]})
        self.assertFalse(r.ok)
        self.assertTrue(any("250" in e for e in r.errors))

    def test_new_tool_rejected(self):
        p = next(p for p in self.on_page if "Snowflake" not in self.bank.role_lines[tuple(p["role"])])
        r = self.apply({"rewordings": [{"id": p["entry_id"], "text": p["text"].rstrip(".") + " in Snowflake."}]})
        self.assertFalse(r.ok)
        self.assertTrue(any("Snowflake" in e for e in r.errors))

    def test_skills_tool_on_wrong_role_rejected(self):
        # Okta is in the master's Skills, but only Fernhill Software's lines name it.
        p = self.mfm()
        self.assertNotIn("Okta", self.bank.role_lines[tuple(p["role"])])
        r = self.apply({"rewordings": [{"id": p["entry_id"], "text": p["text"].rstrip(".") + " with Okta."}]})
        self.assertFalse(r.ok)
        self.assertTrue(any("Okta" in e for e in r.errors))

    def mfm(self):
        return next(p for p in self.on_page if p["role"][0] == "Bramble Analytics")

    def test_lowercase_and_unknown_tools_rejected(self):
        # The reviewer's end-to-end case: it shipped with RESULT: PASS before this rule.
        p = self.mfm()
        r = self.apply({"rewordings": [{"id": p["entry_id"],
                                                              "text": p["text"].rstrip(".") + " over gRPC with LangSmith evals."}]})
        self.assertFalse(r.ok)
        self.assertTrue(any("gRPC" in e for e in r.errors), r.errors)
        self.assertTrue(any("LangSmith" in e for e in r.errors), r.errors)

    def test_brand_outside_vocabulary_rejected(self):
        p = self.mfm()
        r = self.apply({"rewordings": [{"id": p["entry_id"], "text": p["text"].rstrip(".") + " with Pinecone."}]})
        self.assertFalse(r.ok)
        self.assertTrue(any("Pinecone" in e for e in r.errors), r.errors)

    def test_unrelated_claim_rejected(self):
        p = self.mfm()
        r = self.apply({"rewordings": [{"id": p["entry_id"],
                                                              "text": "Negotiated vendor contracts and closed the office lease renewal."}]})
        self.assertFalse(r.ok)
        self.assertTrue(any("keeps too little" in e for e in r.errors), r.errors)

    def test_added_claim_rejected_even_when_the_bullet_is_kept_whole(self):
        # Keeping every word passes the 45% rule; the claim tacked on has no tool, number or capital to catch.
        p = self.mfm()
        added = (", which improved team velocity, raised stakeholder trust, shortened vendor onboarding, reduced "
                 "weekly meetings and gave leadership clearer quarterly planning.")
        r = self.apply({"rewordings": [{"id": p["entry_id"], "text": p["text"].rstrip(".") + added}]})
        self.assertFalse(r.ok)
        self.assertTrue(any("adds too much" in e for e in r.errors), r.errors)

    def test_summary_field_rejected(self):
        # Résumés have no summary or headline (2026-11-26): a patch that writes one fails and says why.
        r = self.apply({"summary": WORDS(30)})
        self.assertFalse(r.ok)
        self.assertTrue(any(e.startswith("summary:") for e in r.errors), r.errors)
        self.assertFalse(any("unknown fields" in e for e in r.errors), r.errors)

    def test_tool_in_skills_label_rejected(self):
        s0 = self.dj["candidate_skills"][0]
        r = self.apply({"skills": [{"label": "Pinecone and " + s0["label"], "items": s0["items"]}]})
        self.assertFalse(r.ok)
        self.assertTrue(any("Pinecone" in e for e in r.errors), r.errors)

    def test_real_wordings_pass_the_scope_rules(self):
        # False rejects bias the A/B pass rate: every bank bullet reworded to itself passes, real rewordings of one
        # fact almost all pass (SQL on a role whose master lines never name it is the deliberate exception).
        errs = [e.id for e in self.bank.entries if self.ap.rewording_errors(e, e.text, self.bank, VOCAB)]
        self.assertEqual(errs, [])
        # Rewordings: overlap 0.5, or 0.25 with a shared number (same_fact's containment rule also pairs a two-fact
        # bullet with one of its facts, which is not a rewording of it).
        reworded = lambda x, y: (bk._jaccard(x.text, y.text) >= 0.5
                                 or (set(x.numbers) & set(y.numbers) and bk._jaccard(x.text, y.text) >= 0.25))
        pairs = [(x, y) for x in self.bank.entries for y in self.bank.entries
                 if x is not y and x.role == y.role and reworded(x, y)]
        bad = [(x.id, y.text) for x, y in pairs if self.ap.rewording_errors(x, y.text, self.bank, VOCAB)]
        self.assertLessEqual(len(bad), len(pairs) // 50, bad[:5])

    def test_skill_items_must_be_candidates(self):
        r = self.apply({"skills": [{"label": "Data", "items": ["Snowflake"]}]})
        self.assertFalse(r.ok)

    def test_good_patch_rewords_and_records(self):
        p = self.on_page[0]
        r = self.apply({"rewordings": [{"id": p["entry_id"], "text": p["text"]}], "notes": ["Check X."]})
        self.assertTrue(r.ok, r.errors)
        doc = yaml.safe_load((self.folder / "resume.yaml").read_text())
        self.assertNotIn("summary", doc)
        self.assertIn("Check X.", (self.folder / "notes.md").read_text())

    def test_refill_after_longer_rewording(self):
        # Page cost: one per bullet, plus 3 for a bullet with the marker phrase, at most 12. Redraft with that
        # measure, so candidates get filled; a longer rewording then pushes some off.
        marker = "for the internal teams and their own clients"
        def text(b):
            return b["text"] if isinstance(b, dict) else str(b)
        def pages(d):
            cost = sum(len(r["bullets"]) for r in d["experience"])
            cost += 3 * any(marker in text(b) for r in d["experience"] for b in r["bullets"])
            return 1 if cost <= 12 else 2
        self.draft.draft(self.folder, self.bank, VOCAB, pages=pages, build=fake_build, run_check=OK)
        doc0 = yaml.safe_load((self.folder / "resume.yaml").read_text())
        before = sum(len(r["bullets"]) for r in doc0["experience"])
        dj = json.loads((self.folder / "draft.json").read_text())
        p = next(p for p in dj["picks"] if p["filled"] and p["required"])
        r = self.apply({"rewordings": [{"id": p["entry_id"], "text": p["text"].rstrip(".") + " " + marker + "."}]},
                       pages=pages)
        self.assertTrue(r.ok, r.errors)
        doc = yaml.safe_load((self.folder / "resume.yaml").read_text())
        self.assertEqual(pages(doc), 1)
        self.assertLess(sum(len(x["bullets"]) for x in doc["experience"]), before)
        self.assertIn("LEFT OUT after the patch", (self.folder / "notes.md").read_text())

    def test_failed_check_restores_draft(self):
        names = ["resume.yaml", "notes.md", "draft.json", "brief.md"]
        before = {n: (self.folder / n).read_bytes() for n in names}
        r = self.apply({}, check_ok=False)
        self.assertFalse(r.ok)
        self.assertTrue(any(e.startswith("FAIL") for e in r.errors))
        self.assertEqual({n: (self.folder / n).read_bytes() for n in names}, before)

    def test_error_mid_apply_restores_draft(self):
        names = ["resume.yaml", "notes.md", "draft.json", "brief.md"]
        before = {n: (self.folder / n).read_bytes() for n in names}

        def hung(folder):
            raise SystemExit("FAIL: Chrome timed out")  # build.die exits; it doesn't raise an Exception
        with self.assertRaises(SystemExit):
            self.ap.apply_patch(self.folder, {"verdict": VERDICT}, self.bank, VOCAB,
                                pages=fake_pages(14), build=hung,
                                run_check=OK)
        self.assertEqual({n: (self.folder / n).read_bytes() for n in names}, before)


@unittest.skipUnless(chrome_ok(), "needs Chrome and pdfinfo")
class ApplyPatchIntegrationTest(unittest.TestCase):
    def test_good_patch_passes_real_check(self):
        import apply_patch
        import draft
        b = bk.build_bank(ROOT, VOCAB)
        with tempfile.TemporaryDirectory() as tmp:
            folder = make_folder(tmp, "larkspur")
            self.assertEqual(draft.draft(folder, b, VOCAB).status, "drafted")
            r = apply_patch.apply_patch(folder, {"verdict": VERDICT}, b, VOCAB)
            self.assertTrue(r.ok, r.errors)
            self.assertNotIn("summary", yaml.safe_load((folder / "resume.yaml").read_text()))
            self.assertEqual(json.loads((folder / "profile.json").read_text())["personalInformation"]["summary"], "")
            self.assertNotIn('class="summary"', (folder / "resume.html").read_text())

    def test_letter_required_patch_without_letter_fails_naming_it(self):
        import apply_patch
        import draft
        b = bk.build_bank(ROOT, VOCAB)
        with tempfile.TemporaryDirectory() as tmp:
            folder = make_folder(tmp, "larkspur", letter=True)
            self.assertEqual(draft.draft(folder, b, VOCAB).status, "drafted")
            r = apply_patch.apply_patch(folder, {"verdict": VERDICT}, b, VOCAB)
            self.assertFalse(r.ok)
            self.assertTrue(any("cover letter required" in e for e in r.errors), r.errors)


if __name__ == "__main__":
    unittest.main()
