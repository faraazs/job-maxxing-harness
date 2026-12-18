"""The writing-rules lint: the countable tells it fails, and the plain text it must leave alone."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".claude" / "skills" / "writing-rules"))
from lint import first_sentence, lint  # noqa: E402

STORY = ("At Tidewater Labs, reporting ran on one-off queries. I worked with the CTO to refactor the data schema and move "
         "those queries into shared views and functions in Postgres (all under version control). Then I retired about "
         "150 custom reports. Maintenance went down. I also wrote the resources that showed people how to use the "
         "library properly, which took longer than the migration did.")


def letter(opening, close="I can start two weeks after an offer."):
    return f"Dear Brightloom team,\n\n{opening}\n\n{STORY}\n\n{close}\n\nThank you,\nSam Doe\n"


GOOD = letter("Your customers build their own data models, and at Tidewater Labs I rebuilt one: the schema behind the "
              "reporting platform.")


class LintTest(unittest.TestCase):
    def fails(self, text, kind="cover"):
        return lint(text, kind)[0]

    def test_plain_letter_passes(self):
        self.assertEqual(self.fails(GOOD), [])

    def test_first_sentence_must_carry_the_candidates_own_fact(self):
        bad = letter("Brightloom is growing its mid-market team this year. I rebuilt a reporting schema at Tidewater Labs.")
        self.assertTrue(any("first sentence" in f for f in self.fails(bad)))
        self.assertEqual(first_sentence(GOOD)[:14], "Your customers")

    def test_any_em_dash_fails(self):
        self.assertTrue(any("em dash" in f for f in self.fails(GOOD.replace("Maintenance went down.",
                                                                            "Maintenance went down \u2014 a lot."))))
        self.assertTrue(any("em dash" in f for f in self.fails("Built the report library \u2014 150 reports retired.",
                                                               "resume")))

    def test_date_ranges_are_not_dashes(self):
        self.assertEqual(self.fails("Tidewater Labs, May 2024 \u2013 May 2025\nFernhill Software, Dec 2022 \u2013 Oct 2023", "resume"), [])

    def test_talking_about_the_ad_twice_fails_and_once_warns(self):
        once = GOOD.replace("Maintenance went down.", "Maintenance went down, which the posting cares about.")
        f, w = lint(once, "cover")
        self.assertEqual(f, [])
        self.assertTrue(any("posting" in x for x in w))
        twice = once.replace("I can start", "Your job description fits. I can start")
        self.assertTrue(any("mentions of the ad" in x for x in self.fails(twice)))

    def test_staged_setups_fail_at_two(self):
        text = GOOD.replace("Then I retired", "The step that made it hold was the rollout. Then I retired") \
                   .replace("I can start", "The part of this role I'd most like to own is onboarding. I can start")
        self.assertTrue(any("staged setups" in x for x in self.fails(text)))

    def test_enthusiasm_and_fit_stock_phrases_fail(self):
        for phrase in ("I'm excited about this role.", "I was drawn to your mission.", "I am genuinely interested.",
                       "I believe my background makes me a strong fit.", "This would streamline onboarding.",
                       "Built the library, enabling faster reporting."):
            self.assertTrue(self.fails(GOOD.replace("Maintenance went down.", phrase)), phrase)

    def test_two_contrast_frames_fail(self):
        text = GOOD.replace("Maintenance went down.", "It's not a reporting problem, it's a conventions problem. "
                                                      "The work was more than just a migration.")
        self.assertTrue(any("filler" in x for x in self.fails(text)))

    def test_storyscope_metaphors_and_trait_labels_fail(self):
        for phrase in ("Reporting became the north star.", "I'm a natural problem-solver.", "That project lit me up.",
                       "Data quality is at the heart of it.", "It built the muscle for audits.",
                       "Onboarding was the engine behind retention."):
            self.assertTrue(any("tell" in x for x in self.fails(GOOD.replace("Maintenance went down.", phrase))),
                            phrase)

    def test_one_stated_lesson_warns_and_two_fail(self):
        once = GOOD.replace("Maintenance went down.", "Maintenance went down, and that taught me to write docs first.")
        f, w = lint(once, "cover")
        self.assertEqual(f, [])
        self.assertTrue(any("stated lesson" in x for x in w))
        twice = once.replace("I can start", "That's why I like this work. I can start")
        self.assertTrue(any("stated lessons" in x for x in self.fails(twice)))

    def test_long_sentences_and_many_asides_warn(self):
        long_ = ("I worked with the CTO to refactor the data schema behind the reporting platform and move every one-off "
                 "query into shared views and functions in Postgres under version control.")
        text = letter(" ".join([long_] * 5))
        self.assertTrue(any("long sentences" in x for x in lint(text, "cover")[1]))
        self.assertFalse(any("long sentences" in x for x in lint(GOOD, "cover")[1]))
        asides = GOOD.replace("Maintenance went down.", "Maintenance (the weekly kind) went down (a lot) for (most) teams.")
        self.assertTrue(any("asides" in x for x in lint(asides, "cover")[1]))
        self.assertFalse(any("asides" in x for x in lint(asides, "resume")[1]))

    def test_paraphrasing_the_employer_back_warns_once_and_fails_twice(self):
        once = GOOD.replace("I can start", "Your platform lets teams build their own CRM. I can start")
        self.assertEqual(self.fails(once), [])
        self.assertTrue(any("about the employer" in w for w in lint(once, "cover")[1]))
        twice = once.replace("Then I retired", "Brightloom sells to fast-growing startups. Then I retired")
        self.assertTrue(any("describe the employer" in x for x in self.fails(twice)))

    def test_employer_fact_joined_to_the_candidates_fact_is_fine(self):
        self.assertEqual(lint(GOOD, "cover")[1], [])

    def test_the_part_staging_counts_as_a_setup(self):
        text = GOOD.replace("Then I retired", "Identity is the part I know best. Then I retired") \
                   .replace("I can start", "AI is the part I build with now. I can start")
        self.assertTrue(any("staged setups" in x for x in self.fails(text)))

    def test_unnamed_superlative_sources_fail(self):
        for phrase in ("It read guidance from the industry's best sources.", "Experts agree this works.",
                       "Studies show this works."):
            self.assertTrue(self.fails(GOOD.replace("I can start", phrase + " I can start")), phrase)
        self.assertEqual(self.fails(GOOD.replace("I can start", "It read guidance from industry sources. I can start")), [])

    def test_long_letter_paragraph_warns(self):
        long_p = " ".join(["I rebuilt the shared views in Postgres for the support team."] * 10)
        text = GOOD.replace(STORY, long_p)
        self.assertTrue(any("runs" in w and "words" in w for w in lint(text, "cover")[1]))

    def test_resume_text_skips_the_letter_only_rules(self):
        bullets = "Retired about 150 custom reports into a global report library.\nWrote Python and Pandas scripts."
        self.assertEqual(self.fails(bullets, "resume"), [])


if __name__ == "__main__":
    unittest.main()
