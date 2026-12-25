"""Our own answer to Wellfound's "What interests you" box: which jobs get one, and how it reaches the form."""
import unittest

from watcher.config import load_config
from watcher.intro import LEAD, NOTES_MAX, add_to_profile, wants_intro


class IntroTest(unittest.TestCase):
    def test_only_wellfound_forms_and_only_when_on(self):
        self.assertTrue(wants_intro("https://wellfound.com/jobs/1-solutions-engineer"))
        self.assertTrue(wants_intro("https://www.wellfound.com/jobs/1"))
        for url in ("https://notwellfound.com/jobs/1", "https://jobs.ashbyhq.com/x?from=wellfound.com", "", None):
            self.assertFalse(wants_intro(url), url)
        self.assertFalse(wants_intro("https://wellfound.com/jobs/1", on=False))

    def test_shipped_off(self):
        self.assertFalse(load_config(env={}).intro_messages)

    def test_the_answer_leads_and_whole_note_lines_fill_what_is_left(self):
        notes = "Travel: up to 50%.\n" + "x" * 1900 + "\nNotice: 14 days."
        src = {"additionalInfo": notes, "skills": [1]}
        out = add_to_profile(src, "I built  a thing.\n")
        lines = out["additionalInfo"].splitlines()
        self.assertEqual(lines, [LEAD + "I built a thing.", "Travel: up to 50%.", "Notice: 14 days."])
        self.assertLessEqual(len(out["additionalInfo"]), NOTES_MAX)
        self.assertEqual((src["additionalInfo"], out["skills"]), (notes, [1]))

    def test_no_text_changes_nothing(self):
        self.assertEqual(add_to_profile({"additionalInfo": "a"}, " "), {"additionalInfo": "a"})


if __name__ == "__main__":
    unittest.main()
