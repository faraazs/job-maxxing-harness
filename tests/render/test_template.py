import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "render"))
import build  # noqa: E402

PI = {"firstName": "Ada", "lastName": "Lovelace", "phone": "7135550100", "email": "ada@example.com",
      "linkedinUrl": "https://www.linkedin.com/in/ada", "githubUrl": "https://github.com/ada"}
DOC = {"location_line": "Denver, CO",
       "experience": [{"company": "Acme", "title": "Engineer", "dates": "2024 – 2025", "bullets": ["Did a thing."]}],
       "skills": [{"label": "Data", "items": ["SQL", "Python"]}],
       "education": [{"school": "UH", "degree": "BS, Mathematics", "dates": "2018 – 2020"}]}


class TemplateTest(unittest.TestCase):
    def setUp(self):
        self.html = build.render_html(DOC, PI, 10.5, 0.5)

    def test_render_meta_kept_for_check_py(self):
        self.assertIn('<meta name="render" content="font=10.5pt margin=0.5in">', self.html)

    def test_name_and_contact_share_the_header_row(self):
        header = re.search(r"<header>(.*?)</header>", self.html, re.S).group(1)
        self.assertIn('class="name"', header)
        lines = re.findall(r'<p class="contact-line">(.*?)</p>', header, re.S)
        self.assertEqual(len(lines), 2)
        self.assertIn("Denver, CO", lines[0])
        self.assertIn("ada@example.com", lines[0])
        self.assertIn("linkedin.com/in/ada", lines[1])
        self.assertIn("github.com/ada", lines[1])

    def test_us_citizen_ends_the_second_contact_row(self):
        html = build.render_html(DOC, PI, 10.5, 0.5, {"visaType": "US Citizen", "needsSponsorship": False})
        lines = re.findall(r'<p class="contact-line">(.*?)</p>', html, re.S)
        self.assertNotIn("citizen", lines[0])
        self.assertTrue(lines[1].endswith('<span class="ci">U.S. citizen</span>'), lines[1])

    def test_no_citizen_line_without_us_citizenship(self):
        self.assertNotIn("citizen", self.html)
        html = build.render_html(DOC, PI, 10.5, 0.5, {"visaType": "H-1B", "needsSponsorship": True})
        self.assertNotIn("citizen", html)

    def test_no_summary_experience_follows_the_name_row(self):
        # Plain chronological page (2026-11-26): no summary, profile or headline line.
        self.assertNotIn('class="summary"', self.html)
        self.assertRegex(self.html, r"</header>\s*<h2>Experience</h2>")
        heads = re.findall(r"<h2>(.*?)</h2>", self.html)
        self.assertEqual(heads, ["Experience", "Skills", "Education"])

    def test_a_leftover_summary_key_is_ignored(self):
        html = build.render_html({**DOC, "summary": "Builds business systems."}, PI, 10.5, 0.5)
        self.assertNotIn("Builds business systems", html)

    def test_navy_only_on_name_headings_and_rules(self):
        self.assertRegex(self.html, r"\.name \{[^}]*color: #1f3a5f")
        self.assertRegex(self.html, r"h2 \{[^}]*color: #1f3a5f")
        body = re.search(r"body \{([^}]*)\}", self.html).group(1)
        self.assertNotIn("#1f3a5f", body)

    def test_role_head_reads_title_comma_company(self):
        text = re.sub(r"<[^>]+>", "", re.search(r'<div class="role-head">(.*?)</div>', self.html, re.S).group(1))
        self.assertIn("Engineer, Acme", " ".join(text.split()))


if __name__ == "__main__":
    unittest.main()
