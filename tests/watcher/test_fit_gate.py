"""The gate fixes from the first six shadow jobs (2026-11-23, spike results §6). Posting lines are quoted from
the real postings (Clera, MeridianLink, Vega, Natera, Reltio, PointClickCare), refetched on 2026-11-23."""
import json
import unittest

from tests.watcher import test_submitter as tsm, test_tailor_api as tta
from tests.watcher.test_main_api import CFG, NOW
from tests.watcher.test_tailor_queue import add_kept
from watcher import db, digest, tailor_queue as tq
from watcher.fit import WOULD_APPLY, counts_as_apply, parse_verdict, verdict_line, would_apply
from watcher.geo import all_keys, best_key, effective_workplace
from watcher.lanes import lane_of
from watcher.level import min_years

LAUNCH = ["remote", "nyc", "la"]
MERIDIAN = ("• 6–9 years in software, solutions, integration, or implementation engineering, including 2+ years "
            "shipping LLM workflows in production.")
VEGA = ("Our results: 10x YoY revenue growth, and on track for $XXM run-rate in under 2 years.\n"
        "- 4+ years in implementation, onboarding, or professional services\n"
        "We come into the office 4 days per week, creating space to collaborate.\n#BI-Remote")
CLERA = "About the role.\nOn-site in New York, New York, United States.\n- At least 3 years of experience in applied ML."
POINTCLICKCARE = ("The Manager, Professional Services will lead a hybrid team of Project Managers.\n"
                  "For Remote Roles: If this role is remote, there will be in-office events that will require travel.\n"
                  "For Hybrid Roles: If this role is Hybrid, there will be an expectation to reside within commutable distance.")
RELTIO_LOC = "Colorado, Illinois, Georgia, Florida, Washington DC, New York, Massachusetts"


class PeopleManagerTitleTest(unittest.TestCase):
    def test_manager_of_a_team_is_skipped(self):
        for t in ["(US) Manager, Professional Services", "Manager, Professional Services", "Manager of Implementation",
                  "Sr. Manager - Customer Success Engineering"]:
            with self.subTest(title=t):
                self.assertIsNone(lane_of(t))

    def test_titles_ending_in_manager_keep_their_lanes(self):
        for t, lane in [("Implementation Manager", "A"), ("Technical Account Manager", "A"), ("Technical Product Manager", "F"),
                        ("Founding Implementation Manager", "A"), ("Sr EHR Implementation Manager", "A")]:
            with self.subTest(title=t):
                self.assertEqual(lane_of(t), lane)


class YearsTest(unittest.TestCase):
    def test_years_in_a_field_count_without_the_word_experience(self):
        self.assertEqual(min_years(MERIDIAN), 6)
        self.assertEqual(min_years(VEGA), 4)

    def test_company_age_is_not_a_years_ask(self):
        self.assertIsNone(min_years("Our results: 10x YoY revenue growth, and on track for $XXM run-rate in under 2 years."))

    def test_company_history_is_not_a_years_ask(self):
        # Without the word "experience", only "N+ years" or a range counts as an ask.
        for t in ["We have 10 years of growth behind us.", "Ranked a top workplace for 8 years in a row.",
                  "We plan to triple within 2-3 years in this market."]:
            with self.subTest(text=t):
                self.assertIsNone(min_years(t))

    def test_a_range_starting_at_six_passes_the_level_rule(self):
        # the rule is "more than about 6 years", and a range counts by its minimum.
        self.assertFalse(min_years(MERIDIAN) > 6)


class WorkModeTest(unittest.TestCase):
    def test_an_onsite_line_beats_the_ats_remote_flag(self):
        wp = effective_workplace(CLERA, "Remote")
        self.assertEqual(wp, "OnSite")
        self.assertEqual(best_key("New York", wp, LAUNCH), "nyc")

    def test_days_a_week_in_the_office_is_hybrid(self):
        self.assertEqual(effective_workplace(VEGA, ""), "Hybrid")

    def test_conditional_boilerplate_and_tags_are_not_explicit(self):
        self.assertEqual(effective_workplace(POINTCLICKCARE, "Remote"), "Remote")
        self.assertEqual(effective_workplace("#BI-Remote\nWe ship fast.", ""), "")

    def test_explicit_onsite_and_remote_together_hold_the_job(self):
        self.assertIsNone(effective_workplace(CLERA + "\nThis role is fully remote.", "Remote"))

    def test_a_list_of_states_with_the_home_state_is_remote(self):
        self.assertEqual(all_keys(RELTIO_LOC, ""), ["remote"])
        self.assertEqual(best_key(RELTIO_LOC, "", LAUNCH), "remote")

    def test_a_list_of_states_without_the_home_state_has_no_key(self):
        # a state list means remote for residents of those states; the user lives in the home state (places.yaml).
        self.assertEqual(all_keys("California, New York", "Remote"), [])

    def test_washington_dc_is_one_place_not_a_state_list(self):
        self.assertEqual(all_keys("Washington, DC", "Remote"), ["remote"])
        self.assertEqual(all_keys("Washington, D.C.", ""), [])

    def test_a_city_with_its_state_is_still_the_city(self):
        self.assertEqual(all_keys("New York, New York, United States", ""), ["nyc"])
        self.assertEqual(all_keys("New York, NY", ""), ["nyc"])
        self.assertEqual(all_keys("Austin, Texas", ""), ["austin"])


class VerdictTest(unittest.TestCase):
    def test_verdict_line(self):
        self.assertEqual(verdict_line("# Notes\n\n## Fit verdict\n- stretch: no MDM facts in the master.\n\n## Keywords"),
                         "stretch: no MDM facts in the master.")
        self.assertEqual(verdict_line("## Fit verdict\nApply. The master covers every must-have.\n"),
                         "Apply. The master covers every must-have.")
        self.assertIsNone(verdict_line("## Fit verdict\n- (apply, stretch or skip, then the reason)\n"))

    def test_parse_verdict(self):
        self.assertEqual(parse_verdict("# Notes\n\n## Fit verdict\n- stretch: no MDM facts in the master.\n\n## Keywords"), "stretch")
        self.assertEqual(parse_verdict("## Fit verdict\nApply — the master covers every must-have.\n"), "apply")
        self.assertEqual(parse_verdict("## Fit verdict\n- skip: people-manager role.\n"), "skip")
        self.assertIsNone(parse_verdict("# Notes\nCoverage: 11 of 22 (50%)\n"))
        self.assertIsNone(parse_verdict("## Fit verdict\n- (apply, stretch or skip, then one reason)\n"))

    def test_the_verdict_only_blocks(self):
        self.assertTrue(would_apply(60, None))
        self.assertTrue(would_apply(60, "apply"))
        self.assertFalse(would_apply(60, "stretch"))
        self.assertFalse(would_apply(60, "skip"))
        self.assertFalse(would_apply(WOULD_APPLY - 1, "apply"))
        self.assertFalse(would_apply(None, "apply"))

    def test_the_counts_hold_a_skill_row_with_no_verdict_as_the_submitter_does(self):
        # The six shadow rows of 2026-11-23 carry no verdict; the submitter holds them (no_verdict).
        self.assertFalse(counts_as_apply(60, None, "skill"))
        self.assertFalse(counts_as_apply(60, None, None))  # a NULL engine is the skill
        self.assertFalse(counts_as_apply(60, None, "draft"))  # 2026-11-24: the draft writes one too, so a draft row without it is held
        self.assertTrue(counts_as_apply(60, "apply", "draft"))
        self.assertTrue(counts_as_apply(60, "apply", "skill"))
        self.assertFalse(counts_as_apply(60, "stretch", "draft"))
        self.assertFalse(counts_as_apply(WOULD_APPLY - 1, None, "draft"))

    def test_digest_line_shows_the_verdict_gate(self):
        row = {"company": "Reltio", "title": "Technical Consultant", "state": "done", "fit": 54, "coverage_m": 13,
               "coverage_t": 23, "engine": "skill", "verdict": "stretch"}
        self.assertTrue(digest._tailored_line(row).endswith("below gate (stretch)"))
        self.assertTrue(digest._tailored_line({**row, "verdict": "apply"}).endswith("would apply"))

    def test_digest_line_shows_a_row_with_no_verdict_as_held(self):
        row = {"company": "Natera", "title": "Sr EHR Implementation Manager", "state": "done", "fit": 55,
               "coverage_m": 11, "coverage_t": 22, "engine": "skill", "verdict": None}
        self.assertTrue(digest._tailored_line(row).endswith("held (no verdict)"))
        self.assertTrue(digest._tailored_line({**row, "engine": None}).endswith("held (no verdict)"))
        self.assertTrue(digest._tailored_line({**row, "engine": "draft"}).endswith("held (no verdict)"))
        self.assertTrue(digest._tailored_line({**row, "engine": "draft", "verdict": "apply"}).endswith("would apply"))


class VerdictApiTest(unittest.TestCase):
    setUp, tearDown, call = tta.TailorApiTest.setUp, tta.TailorApiTest.tearDown, tta.TailorApiTest.call

    def _put(self, key, notes):
        files = {"resume.pdf": tta.b64(b"%PDF-1"), "notes.md": tta.b64(notes.encode())}
        body = {"state": "done", "coverage": [17, 28], "notes": [], "files": files}
        return self.call("PUT", f"/v1/batches/{self.bid}/results/{db_slug(self.c, key)}", obj=body)

    def test_a_stretch_verdict_is_stored_and_blocks(self):
        code, body = self._put(self.k1, "# Notes\nCoverage: 17 of 28 (61%)\n\n## Fit verdict\n- stretch: no MDM facts.\n")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["would_apply"], False)
        self.assertEqual(self.c.execute("SELECT verdict FROM tailor_jobs WHERE key = ?", (self.k1,)).fetchone()[0], "stretch")
        self._put(self.k2, "# Notes\nCoverage: 17 of 28 (61%)\n\n## Fit verdict\n- apply: covers the must-haves.\n")
        code, body = self.call("GET", "/v1/status", token=tta.FULL)
        self.assertEqual(json.loads(body)["would_apply_today"], 1)

    def test_a_row_with_no_verdict_is_not_counted(self):
        code, body = self._put(self.k1, "# Notes\nCoverage: 17 of 28 (61%)\n")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["would_apply"], False)
        self.c.execute("UPDATE tailor_jobs SET engine = 'draft' WHERE key = ?", (self.k2,))
        self.c.commit()
        code, body = self._put(self.k2, "# Notes\nCoverage: 17 of 28 (61%)\n")
        self.assertEqual(json.loads(body)["would_apply"], False)  # 2026-11-24: the draft writes a verdict too
        code, body = self._put(self.k2, "# Notes: x\n\n## Fit verdict\napply: covers the must-haves.\n\nCoverage: 17 of 28 (61%)\n")
        self.assertEqual(json.loads(body)["would_apply"], True)
        code, body = self.call("GET", "/v1/status", token=tta.FULL)
        self.assertEqual(json.loads(body)["would_apply_today"], 1)


    def test_the_batch_sends_the_work_mode_the_text_states(self):
        self.c.execute("UPDATE posting_text SET text = ? WHERE key = ?", (CLERA, self.k1))
        self.c.commit()
        code, body = self.call("GET", f"/v1/batches/{self.bid}")
        jobs = {j["key"]: j for j in json.loads(body)["jobs"]}
        self.assertEqual((jobs[self.k1]["workplace"], jobs[self.k2]["workplace"]), ("OnSite", "Remote"))


class SubmitterVerdictTest(tsm.Fixture, unittest.TestCase):
    def test_a_stretch_verdict_holds_a_job_the_score_passes(self):
        k = self.job(fit=60)
        self.c.execute("UPDATE tailor_jobs SET verdict = 'stretch' WHERE key = ?", (k,))
        self.c.commit()
        self.assertEqual(self.gate(k), "fit_verdict")
        self.c.execute("UPDATE tailor_jobs SET verdict = 'apply' WHERE key = ?", (k,))
        self.c.commit()
        self.assertIsNone(self.gate(k))

    def test_a_row_without_a_verdict_is_held(self):
        # Rows tailored before the verdict existed (the six shadow jobs of 2026-11-23, and draft rows before
        # 2026-11-24) carry none.
        k = self.job(fit=60, verdict=None)
        self.assertEqual(self.gate(k), "no_verdict")
        d = self.job(i=2, fit=60, engine="draft", verdict=None)
        self.assertEqual(self.gate(d, engines=("skill", "draft")), "no_verdict")
        a = self.job(i=3, fit=60, engine="draft", verdict="apply")
        self.assertIsNone(self.gate(a, engines=("skill", "draft")))

    def test_a_done_job_meets_the_current_posting_rules(self):
        k = self.job(fit=60)
        self.c.execute("UPDATE postings SET title = '(US) Manager, Professional Services' WHERE key = ?", (k,))
        self.c.commit()
        self.assertEqual(self.gate(k), "recheck:no_lane")


def db_slug(c, key):
    return c.execute("SELECT slug FROM tailor_jobs WHERE key = ?", (key,)).fetchone()[0]


class EnqueueRecheckTest(unittest.TestCase):
    def setUp(self):
        self.c = db.connect(":memory:")
        db.init_schema(self.c)

    def _kept(self, i, title, location, workplace, text, loc_key="remote"):
        k = add_kept(self.c, i)
        self.c.execute("UPDATE postings SET title = ?, location = ?, workplace = ? WHERE key = ?", (title, location, workplace, k))
        self.c.execute("UPDATE posting_text SET text = ? WHERE key = ?", (text, k))
        self.c.execute("UPDATE decisions SET loc_key = ? WHERE key = ?", (loc_key, k))
        self.c.commit()
        return k

    def test_old_decisions_meet_the_new_rules_at_enqueue(self):
        mgr = self._kept(1, "(US) Manager, Professional Services", "Remote - US", "Remote", POINTCLICKCARE)
        clera = self._kept(2, "Implementation Engineer", "New York", "Remote", CLERA)
        ok = self._kept(3, "Implementation Engineer", "US Remote", "Remote", "Remote USA\nBuild integrations.")
        with self.assertLogs("watcher.tailor_queue", "INFO") as logs:
            tq.enqueue_kept(self.c, NOW, CFG, {"TAILOR_DAILY_CAP": "10"})
        self.assertIn(f"recheck dropped {mgr}: no_lane", "\n".join(logs.output))
        queued = {r[0] for r in self.c.execute("SELECT key FROM tailor_jobs")}
        self.assertEqual(queued, {clera, ok})
        d = {r["key"]: r for r in self.c.execute("SELECT key, keep, reason, loc_key FROM decisions")}
        self.assertEqual((d[mgr]["keep"], d[mgr]["reason"]), (0, "recheck:no_lane"))
        self.assertEqual(d[clera]["loc_key"], "nyc")
        self.assertEqual(d[ok]["loc_key"], "remote")

    def test_waiting_counts_without_writing(self):
        mgr = self._kept(1, "(US) Manager, Professional Services", "Remote - US", "Remote", POINTCLICKCARE)
        self._kept(2, "Implementation Engineer", "US Remote", "Remote", "Remote USA\nBuild integrations.")
        self.assertEqual(tq.waiting(self.c, NOW, CFG), 1)
        self.assertEqual(self.c.execute("SELECT keep FROM decisions WHERE key = ?", (mgr,)).fetchone()[0], 1)


class MigrationTest(unittest.TestCase):
    def test_an_old_tailor_jobs_table_gets_the_verdict_column(self):
        c = db.connect(":memory:")
        c.execute("CREATE TABLE tailor_jobs (key TEXT PRIMARY KEY, slug TEXT, batch_id TEXT, state TEXT, engine TEXT, "
                  "attempts INTEGER DEFAULT 0, coverage_m INTEGER, coverage_t INTEGER, fit INTEGER, flags TEXT, notes TEXT, "
                  "queued_at TEXT, updated_at TEXT)")
        c.execute("INSERT INTO tailor_jobs (key, state, fit) VALUES ('k', 'done', 60)")
        db.init_schema(c)
        db.init_schema(c)  # a restart runs it again
        cols = [r[1] for r in c.execute("PRAGMA table_info(tailor_jobs)")]
        self.assertEqual(cols.count("verdict"), 1)
        self.assertEqual(tuple(c.execute("SELECT fit, verdict FROM tailor_jobs WHERE key = 'k'").fetchone()), (60, None))


if __name__ == "__main__":
    unittest.main()
