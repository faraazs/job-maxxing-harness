import tempfile
import unittest
from pathlib import Path

from watcher import text
from watcher.config import load_config
from watcher.master import MasterFlags, master_flags
from watcher.models import Board, Posting

ROOT = Path(__file__).resolve().parents[2]


class TextTest(unittest.TestCase):
    def test_norm_entities_accents(self):
        self.assertEqual(text.norm("Sr.&amp;nbsp;Ingénieur"), "sr. ingenieur")

    def test_norm_title_drops_brackets_and_region(self):
        self.assertEqual(text.norm_title("Solutions Engineer [Pre-Sales] - U.S. and Canada"), "solutions engineer")
        self.assertEqual(text.norm_title("Forward Deployed Engineer (Remote)"), "forward deployed engineer")

    def test_norm_title_keeps_non_region_suffix(self):
        self.assertEqual(text.norm_title("Implementation Engineer - Payments"), "implementation engineer - payments")
        self.assertEqual(text.norm_title("Forward Deployed Engineer - Remote"), "forward deployed engineer")
        self.assertEqual(text.norm_title("Solutions Engineer - New York"), "solutions engineer")

    def test_strip_html_and_hash(self):
        self.assertEqual(text.strip_html("<p>Hi&nbsp;<b>there</b></p>").split(), ["Hi", "there"])
        self.assertEqual(text.content_hash("A  b"), text.content_hash("a b"))


class ModelsTest(unittest.TestCase):
    def test_posting_key(self):
        p = Posting(ats="ashby", board="acme", job_id="j1", title="t", url="u", location="", workplace="",
                    published=None, comp=[], text=None, company="Acme")
        self.assertEqual(p.key, "ashby:acme:j1")
        self.assertEqual(p.questions, [])
        self.assertEqual(Board("ashby", "acme"), Board("ashby", "acme"))


class ConfigTest(unittest.TestCase):
    def test_config_defaults(self):
        cfg = load_config(env={})
        self.assertEqual(cfg.enabled_locations, ["remote", "nyc", "la", "san_diego", "austin", "miami", "sf", "chicago"])
        self.assertEqual(cfg.enabled_locations, cfg.all_locations)
        self.assertEqual(cfg.ghost_skip, 50)
        self.assertEqual((cfg.poll_priority_s, cfg.poll_rest_s, cfg.priority_cap_per_host), (300, 1800, 150))
        self.assertEqual(cfg.cooldown_days, 90)
        self.assertEqual(cfg.reach[0]["slug"], "kestrel")
        self.assertEqual(str(cfg.db_path), "/data/watcher.db")
        self.assertEqual(cfg.master_path, ROOT / "profile" / "master-resume.md")

    def test_no_dead_settings(self):
        # The send cap is submit_cap and the fit bar is WOULD_APPLY; one posting age (apply_max_age_days) rules sends.
        cfg = load_config(env={})
        for name in ("daily_cap", "fit_threshold", "submit_max_age_days"):
            self.assertFalse(hasattr(cfg, name), name)

    def test_env_overrides(self):
        cfg = load_config(env={"WATCHER_DB": "/tmp/x.db", "NTFY_TOPIC": "t", "WATCHER_API_TOKEN": "k"})
        self.assertEqual((str(cfg.db_path), cfg.ntfy_topic, cfg.api_token), ("/tmp/x.db", "t", "k"))


class MasterFlagsTest(unittest.TestCase):
    def test_master_flags_current_master(self):
        f = master_flags(ROOT / "profile" / "master-resume.md")
        self.assertTrue(f.lane_b_ready)
        self.assertTrue(f.salary_floor is not None, "the master's salary floor doesn't parse")  # no figure in output

    def test_master_flags_filled(self):
        p = Path(tempfile.mkdtemp()) / "m.md"
        p.write_text("- **Salary floor, for postings with no range:** $130K\n"
                     "- **Sales and SME work:** Ran 40 demos _(e.g. demos)_\n")
        self.assertEqual(master_flags(p), MasterFlags(True, 130000))

    def test_placeholder_only_counts_as_blank(self):
        p = Path(tempfile.mkdtemp()) / "m.md"
        p.write_text("- **Salary floor, for postings with no range:** _(e.g. $120K)_\n"
                     "- **Sales and SME work:** _(e.g. demos, scoping calls, deals supported)_\n")
        self.assertEqual(master_flags(p), MasterFlags(False, None))


class CompanyIdTest(unittest.TestCase):
    def test_one_id_for_every_spelling(self):
        from watcher.text import company_id
        for a, b in (("Quillmate", "quillmate-ai"), ("Q-2 AI", "q-2%20ai"), ("Acme, Inc.", "acme"), ("Larkspur Tech Inc", "larkspur-tech-inc")):
            self.assertEqual(company_id(a), company_id(b), (a, b))
        self.assertNotEqual(company_id("X AI"), company_id("X Labs"))  # too little left without the ending
        self.assertNotEqual(company_id("Acme"), company_id("Acme Health"))
        self.assertEqual(company_id(None), "")


if __name__ == "__main__":
    unittest.main()
