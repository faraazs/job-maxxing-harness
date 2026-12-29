"""The writing-rules lint: the countable tells it fails, and the plain text it must leave alone."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".claude" / "skills" / "writing-rules"))
from lint import first_sentence, lint, lint_answers  # noqa: E402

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


INTRO = ("I've spent most of my time on rollouts where the customer had nobody technical on site, and Fernhill's clinics "
         "are in the same spot. Last year I moved a hospital group's sign-in onto a new system, from the first discovery "
         "call through the week after go-live. I wrote the setup guide their front desk still uses. I could walk you "
         "through how I'd run a first clinic visit.")


class IntroTest(unittest.TestCase):
    def fails(self, text):
        return lint(text, "intro")[0]

    def test_the_skills_example_passes(self):
        self.assertEqual(lint(INTRO, "intro"), ([], []))
        skill = (ROOT / ".claude" / "skills" / "intro-message" / "SKILL.md").read_text()
        quoted = "\n".join(l[2:] for l in skill.splitlines() if l.startswith("> "))
        self.assertEqual(quoted.split(), INTRO.split())

    def test_opening_on_the_company_fails(self):
        self.assertTrue(any("first sentence" in f for f in self.fails(
            "Fernhill sells to clinics. " + INTRO)))

    def test_length(self):
        self.assertTrue(any("words" in f for f in self.fails("I did a rollout like this.")))
        self.assertTrue(any("words" in f for f in self.fails(INTRO + " I did it again there." * 12)))

    def test_harness_the_noun_is_fine_and_the_verb_is_not(self):
        self.assertEqual(self.fails(INTRO.replace("the setup guide", "the eval harness")), [])
        self.assertTrue(self.fails(INTRO.replace("I wrote the setup guide", "I helped them harness data and wrote the guide")
                                   .replace("helped them", "wanted to")))

    def test_a_chat_greeting_and_name_are_fine(self):
        self.assertEqual(lint(f"Hi Dana,\n\n{INTRO}\n\nSam", "intro"), ([], []))

    def test_no_pay_contact_details_or_ad_talk(self):
        for extra in ("I'm looking for $150K.", "Write to me at sam@example.com.", "The posting fits me."):
            self.assertTrue(self.fails(f"{INTRO} {extra}"), extra)


MASTER = ("Built an import tool that checks customer payroll files for errors, with reports that list the bad rows. "
          "Changes ship through a weekly release after the team tests them on a copy of the data.")
OWN = "## What broke?\n\nPayroll exports. People kept getting paid a day late, and it was the time zone on one job.\n"


class AnswersTest(unittest.TestCase):
    def run_answers(self, text, said=""):
        fails, warns = [], []
        lint_answers(text, fails, warns, master=MASTER, said=said)
        return fails, warns

    def test_the_candidates_own_words_pass(self):
        self.assertEqual(self.run_answers(OWN), ([], []))

    def test_two_runs_copied_from_the_master_fail_and_one_warns(self):
        one = "## Q\n\nI built an import tool that checks customer payroll files.\n"
        two = one + "\nChanges ship through a weekly release after testing.\n"
        self.assertEqual(len(self.run_answers(one)[0]), 0)
        self.assertTrue(any("copied" in w for w in self.run_answers(one)[1]))
        self.assertTrue(any("copied" in f for f in self.run_answers(two)[0]))

    def test_words_from_their_reply_are_not_copying(self):
        text = "## Q\n\nChanges ship through a weekly release after testing.\n"
        self.assertTrue(self.run_answers(text)[1])
        self.assertEqual(self.run_answers(text, said="changes ship through a weekly release after")[1], [])

    def test_stacked_lists_long_answers_and_equal_lengths_warn(self):
        lists = "## Q\n\nIt has a cart, a catalog and a dashboard. It takes cash, checks and cards.\n"
        self.assertTrue(any("lists" in w for w in self.run_answers(lists)[1]))
        self.assertTrue(any("under 120" in w for w in self.run_answers("## Q\n\n" + "word " * 130)[1]))
        same = "".join(f"## Q{i}\n\n" + "word " * 40 + "\n\n" for i in range(4))
        self.assertTrue(any("same length" in w for w in self.run_answers(same)[1]))

    def test_a_stiff_answer_without_contractions_warns(self):
        stiff = "## Q\n\n" + "I did not trust it so I kept on testing it until it was working. " * 2
        self.assertTrue(any("contractions" in w for w in self.run_answers(stiff)[1]))
        self.assertFalse(any("contractions" in w for w in self.run_answers(stiff.replace("did not", "didn't"))[1]))

    def test_a_file_without_headings_fails(self):
        self.assertTrue(self.run_answers("Just a paragraph.")[0])


if __name__ == "__main__":
    unittest.main()
