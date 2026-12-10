"""The clean-output script: the chat leftovers, attribution lines and odd characters it strips, and the
person's own lines it must leave alone."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".claude" / "skills" / "clean-output" / "clean.py"
sys.path.insert(0, str(SCRIPT.parent))
from clean import clean  # noqa: E402

LETTER = ("Dear Brightloom team,\n\n"
          "Your customers build their own data models, and at Tidewater Labs I rebuilt one: the schema behind the "
          "reporting platform.\n\n"
          "I can start two weeks after an offer. Let me know if a call on Tuesday works.\n\n"
          "Thank you,\nSam Doe\n")


class CleanTest(unittest.TestCase):
    def test_clean_letter_is_untouched(self):
        out, changes, notes = clean(LETTER)
        self.assertEqual(out, LETTER)
        self.assertEqual((changes, notes), ([], []))

    def test_chat_lines_around_the_text_are_removed(self):
        wrapped = ("Sure! Here's a tightened version of the cover letter:\n\n---\n\n" + LETTER +
                   "\n---\n\nWord count: 312\n\nLet me know if you'd like a shorter version or a different tone.\n")
        out, changes, _ = clean(wrapped)
        self.assertEqual(out, LETTER)
        self.assertEqual(len(changes), 5)

    def test_markdown_title_and_fence_are_removed(self):
        out, _, _ = clean("**Cover Letter**\n\n```\n" + LETTER + "```\n")
        self.assertEqual(out, LETTER)

    def test_a_persons_own_closing_line_stays(self):
        for line in ("Let me know if Tuesday works.", "Happy to share the schema docs on a call.",
                     "Would love to hear more about the team."):
            text = f"Hi Dana,\n\nThanks for the note.\n\n{line}\n"
            self.assertEqual(clean(text)[0], text, line)

    def test_an_email_reply_can_open_with_sure(self):
        text = "Sure, Tuesday at 2 works for me.\n\nBest,\nSam\n"
        self.assertEqual(clean(text)[0], text)

    def test_attribution_lines_are_removed_anywhere(self):
        for line in ("🤖 Generated with [Claude Code](https://claude.com/claude-code)",
                     "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>",
                     "Claude-Session: https://claude.ai/code/session_0123",
                     "_Drafted with Claude_", "(Written with the help of ChatGPT)",
                     "This letter was generated with an AI assistant."):
            out, changes, _ = clean(LETTER.replace("Thank you,", f"{line}\n\nThank you,"))
            self.assertEqual(out, LETTER, line)
            self.assertTrue(any("attribution" in c for c in changes), line)

    def test_a_sentence_about_building_with_claude_stays(self):
        text = LETTER.replace("I can start", "At Tidewater Labs I built a support triage agent with Claude's API. I can start")
        self.assertEqual(clean(text)[0], text)

    def test_invisible_and_odd_characters(self):
        dirty = LETTER.replace("Your", "﻿Your").replace("data models", "data​models") \
                      .replace("two weeks", "two weeks").replace("reporting", "re­porting") \
                      .replace("Doe", "Doe ").replace("I can", "I‑can")
        out, changes, _ = clean(dirty)
        self.assertEqual(out, LETTER.replace("data models", "datamodels").replace("I can", "I-can"))
        self.assertTrue(any("invisible" in c and "U+200B" in c for c in changes))
        self.assertTrue(any("odd space" in c and "U+00A0" in c for c in changes))

    def test_quotes_and_ellipsis_are_straightened_unless_kept(self):
        text = "I haven’t seen a “schema” like it…\n"
        self.assertEqual(clean(text)[0], "I haven't seen a \"schema\" like it...\n")
        self.assertEqual(clean(text, quotes=False)[0], text)

    def test_dashes_are_reported_not_swapped(self):
        text = "Tidewater Labs, 2021 – 2023. Built it — fast.\n"
        out, changes, notes = clean(text)
        self.assertEqual(out, text)
        self.assertEqual(changes, [])
        self.assertTrue(notes and "em dash" in notes[0])

    def test_edges_off_leaves_a_lone_line_alone(self):
        self.assertEqual(clean("Sure.", edges=False)[0], "Sure.")

    def test_cli_check_write_and_stdin(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cover-letter.txt"
            f.write_text("Here's the draft:\n\n" + LETTER)
            run = lambda *a, **k: subprocess.run([sys.executable, str(SCRIPT), *a], capture_output=True, text=True, **k)
            self.assertEqual(run(str(f)).returncode, 1)
            self.assertEqual(run(str(f), "--write").returncode, 0)
            self.assertEqual(f.read_text(), LETTER)
            self.assertEqual(run(str(f)).returncode, 0)
            piped = run("-", input="Absolutely! Here is the reply:\n\nThanks, Dana.\n")
            self.assertEqual(piped.stdout, "Thanks, Dana.\n")
            self.assertIn("opening chat line", piped.stderr)


if __name__ == "__main__":
    unittest.main()
