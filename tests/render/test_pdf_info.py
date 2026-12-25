import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "render"))
import build  # noqa: E402

CREATOR = rb"/Creator (Mozilla/5.0 \(X11; Linux x86_64\) AppleWebKit/537.36 \(KHTML, like Gecko\) HeadlessChrome/158.0.0.0)"
INFO = b"%PDF-1.4\n<<" + CREATOR + b"\n/Producer (Skia/PDF m158)>>\n%%EOF"


def chrome_ok():
    try:
        build.find_chrome()
    except SystemExit:
        return False
    return shutil.which("pdfinfo") is not None


class CleanPdfInfoTest(unittest.TestCase):
    def clean(self, author, data=INFO):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "r.pdf"
            pdf.write_bytes(data)
            done = build.clean_pdf_info(pdf, author)
            return done, pdf.read_bytes()

    def test_author_replaces_creator_at_the_same_length(self):
        done, out = self.clean("Jordan Rivera")
        self.assertTrue(done)
        self.assertNotIn(b"Creator", out)
        self.assertNotIn(b"Headless", out)
        self.assertIn(b"/Author (Jordan Rivera)", out)
        self.assertEqual(len(out), len(INFO))
        self.assertTrue(out.endswith(INFO[INFO.index(b"\n/Producer"):]))

    def test_parentheses_and_accents(self):
        self.assertIn(rb"/Author (Jordan \(Jo\) Rivera)", self.clean("Jordan (Jo) Rivera")[1])
        self.assertIn(b"/Author <FEFF005A006F00EB>", self.clean("Zoë")[1])

    def test_name_too_long_still_drops_the_creator(self):
        done, out = self.clean("J" * 500)
        self.assertTrue(done)
        self.assertNotIn(b"Creator", out)
        self.assertNotIn(b"Author", out)
        self.assertEqual(len(out), len(INFO))

    def test_no_creator_leaves_the_file_alone(self):
        self.assertEqual(self.clean("Jordan Rivera", b"%PDF-1.4\n%%EOF"), (False, b"%PDF-1.4\n%%EOF"))

    @unittest.skipUnless(chrome_ok(), "needs Chrome and pdfinfo")
    def test_real_chrome_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            html, pdf = Path(tmp) / "r.html", Path(tmp) / "r.pdf"
            html.write_text("<title>Test</title><p>Hello</p>")
            build.print_pdf(html, pdf, author="Jordan Rivera")
            r = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True)
            self.assertRegex(r.stdout, r"Author:\s+Jordan Rivera")
            self.assertNotIn("Creator:", r.stdout)
            self.assertEqual(r.stderr, "")
            self.assertEqual(build.page_count(pdf), 1)


if __name__ == "__main__":
    unittest.main()
