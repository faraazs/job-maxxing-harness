import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tailor"))
from bank import Entry  # noqa: E402
from keywords import Keywords  # noqa: E402
from select_bullets import select  # noqa: E402

NEW, OLD = ("New", "Eng"), ("Old", "Analyst")
ORDER = [NEW, OLD]


def E(i, role=NEW, kws=(), lanes=(), uses=1, keep=False, text=None):
    return Entry(id=f"e{i}", role=role, text=text or f"alpha{i} beta{i} gamma{i} delta{i}", lanes=frozenset(lanes),
                 keywords=frozenset(kws), numbers=(), uses=uses, keep=keep, source="base:A")


def picks(out, role):
    return dict(out)[role]


class SelectTest(unittest.TestCase):
    def test_every_role_gets_a_required_pick(self):
        out = select([E(1), E(2, role=OLD)], ORDER, Keywords(["SQL"], []), "A")
        self.assertEqual([r for r, _ in out], ORDER)
        self.assertTrue(picks(out, NEW)[0].required)
        self.assertTrue(picks(out, OLD)[0].required)

    def test_keep_is_required(self):
        out = select([E(1, kws=["SQL"]), E(2, keep=True)], ORDER, Keywords(["SQL"], []), "A")
        req = [p.entry_id for p in picks(out, NEW) if p.required]
        self.assertEqual(sorted(req), ["e1", "e2"])

    def test_keep_fact_survives_a_better_wording(self):
        keep_txt = "Rebuilt the onboarding portal for hospital clients in Python"
        better = "Rebuilt the onboarding portal for hospital clients in Python and SQL"
        fillers = [E(i, kws=["SQL", "dbt"]) for i in range(3, 10)]  # outscore the better wording, filling the cap
        out = select([E(1, kws=["SQL"], text=better), E(2, keep=True, text=keep_txt), *fillers], ORDER,
                     Keywords(["SQL", "dbt"], []), "A")
        fact = [p for p in picks(out, NEW) if p.entry_id in ("e1", "e2")]
        self.assertEqual(len(fact), 1)  # one wording of the fact, not both
        self.assertTrue(fact[0].required and fact[0].keep)

    def test_score_weights(self):
        terms = [f"t{i}" for i in range(12)]
        out = select([E(1, kws=["t0"]), E(2, kws=["t11"]), E(3, lanes=["A"]), E(4, uses=3)], ORDER, Keywords(terms, []), "A")
        s = {p.entry_id: p.score for p in picks(out, NEW)}
        self.assertAlmostEqual(s["e1"], 1.5 + 0.5 * math.log(2))
        self.assertAlmostEqual(s["e2"], 1.0 + 0.5 * math.log(2))
        self.assertAlmostEqual(s["e3"], 2.0 + 0.5 * math.log(2))
        self.assertAlmostEqual(s["e4"], 0.5 * math.log(4))
        self.assertEqual([p.entry_id for p in picks(out, NEW)], ["e3", "e1", "e2", "e4"])

    def test_near_duplicates_dropped(self):
        a = E(1, kws=["SQL"], text="Built SQL reports for regional managers every week")
        b = E(2, text="Built SQL reports for regional managers each week")
        out = select([a, b, E(3)], ORDER, Keywords(["SQL"], []), "A")
        ids = [p.entry_id for p in picks(out, NEW)]
        self.assertIn("e1", ids)
        self.assertNotIn("e2", ids)

    def test_rewordings_sharing_a_number_are_one_fact(self):
        a = E(1, kws=["SQL"], text="Deprecated about 150 custom reports with SQL views")
        b = E(2, text="Deprecated roughly 150 custom reports by moving them into views")  # overlap 0.42
        b = b.__class__(**{**b.__dict__, "numbers": ("150",)})
        a = a.__class__(**{**a.__dict__, "numbers": ("150",)})
        ids = [p.entry_id for p in picks(select([a, b, E(3)], ORDER, Keywords(["SQL"], []), "A"), NEW)]
        self.assertEqual(ids.count("e1") + ids.count("e2"), 1)

    def test_rewordings_sharing_most_words_are_one_fact(self):
        from select_bullets import same_fact
        same = [  # real bank wordings that shipped side by side on one draft page (rehearsal, 2026-11-22)
            ("Wrote communications and usage resources during the rollout so the shared library was used correctly.",
             "Wrote communications and usage resources that extended adoption of the new report library."),
            ("Updated the code and server configurations for hospital systems' auth and IAM solutions, and supported "
             "sales and managed-services teams as a technical SME.",
             "Updated code and server configurations for hospital systems' auth and identity and access management (IAM) "
             "implementations."),
            ("Evaluated Dash.ly as an expansion of the BI and reporting stack in a beta test: rebuilt current dashboards "
             "in it, reviewed customer feedback, and called a no-go on adding it to the application.",
             "Ran a beta test of Dash.ly by redeploying recreations of current dashboards and reviewing customer feedback, "
             "which ended in a no-go."),
            ("Deprecated about 150 custom reports by moving their functionality into a version-controlled global report "
             "library, and wrote communications and usage resources along the way.",
             "Wrote communications and usage resources during the rollout so the shared library was used correctly."),
            # a two-fact bullet that repeats a long run of the other (ClickUp draft, 2026-11-24)
            ("Created automations and integrations with the new SaaS stack so remote owners could share management "
             "and stakeholders had visibility.",
             "Managed the software implementations for a $400K cash ($3.2M total) renovation into a gas station, and "
             "created automations and integrations with the new SaaS stack."),
        ]
        for a_, b_ in same:
            self.assertTrue(same_fact(E(1, text=a_), E(2, text=b_)), (a_[:40], b_[:40]))

    def test_distinct_facts_sharing_some_words_stay_apart(self):
        from select_bullets import same_fact
        apart = [
            ("Worked with the CTO to refactor the data schema for the analytics and reporting platform, moving one-off "
             "queries into version-controlled shared views and functions in Postgres.",
             "Deprecated about 150 custom reports by moving their functionality into a version-controlled global report "
             "library, and wrote communications and usage resources along the way."),
            ("Built a multi-agent delivery system on Claude Code that merged reviewed pull requests to an ecommerce "
             "store's codebase.",
             "Connected agents to tools over MCP and built a shared task hub database that agents read and write."),
        ]
        for a_, b_ in apart:
            self.assertFalse(same_fact(E(1, text=a_), E(2, text=b_)), (a_[:40], b_[:40]))

    def test_different_facts_kept(self):
        a = E(1, text="Wrote Python and Pandas scripts to automate fuel pricing")
        b = E(2, text="Built Power BI dashboards for the regional managers from shared SQL views")
        ids = [p.entry_id for p in picks(select([a, b], ORDER, Keywords([], []), "A"), NEW)]
        self.assertEqual(sorted(ids), ["e1", "e2"])

    def test_caps(self):
        many_new = [E(i, lanes=["A"]) for i in range(10)]
        many_old = [E(100 + i, role=OLD) for i in range(10)]
        out = select(many_new + many_old, ORDER, Keywords([], []), "A")
        self.assertEqual((len(picks(out, NEW)), len(picks(out, OLD))), (6, 2))

    def test_keyword_match_makes_a_role_matching(self):
        many_new = [E(i, kws=["SQL"] if i == 0 else []) for i in range(10)]
        out = select(many_new, ORDER, Keywords(["SQL"], []), "E")  # no entry is tagged lane E
        self.assertEqual(len(picks(out, NEW)), 6)

    def test_role_without_entries_left_out(self):
        out = select([E(1)], ORDER, Keywords([], []), "A")
        self.assertEqual([r for r, _ in out], [NEW])


if __name__ == "__main__":
    unittest.main()


class RealBankKeepTest(unittest.TestCase):
    """Every keep fact in the real bank comes back once, as a required keep pick, for every posting and lane."""
    def test_keep_facts_always_required(self):
        import bank as bank_mod
        import keywords
        from select_bullets import same_fact
        apps = sorted((ROOT / "applications").glob("[0-9]*/posting.md"))
        if not apps:
            self.skipTest("needs the real applications")
        vocab = keywords.load_vocab()
        b = bank_mod.build_bank(ROOT, vocab)
        by_id = {e.id: e for e in b.entries}
        keeps = [e for e in b.entries if e.keep]
        misses = 0
        for md in apps:
            kw = keywords.extract(md.read_text(), vocab)
            for lane in "ABCDEF":
                chosen = {p.entry_id: p for _, ps in select(b.entries, b.role_order, kw, lane) for p in ps}
                for k in keeps:
                    hits = [p for i, p in chosen.items() if by_id[i].role == k.role and same_fact(by_id[i], k)]
                    misses += not any(p.required and p.keep for p in hits)
        self.assertEqual(misses, 0)
