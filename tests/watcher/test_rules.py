import dataclasses
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from watcher.config import load_config
from watcher.db import Seen
from watcher.master import MasterFlags
from watcher.models import Posting
from watcher.rules import RuleContext, evaluate, precheck, rank

NOW = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)
CFG = load_config(env={})
SAL = [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 120000, "maxValue": 150000}]


def P(**kw):
    base = dict(ats="ashby", board="acme", job_id="1", title="Implementation Engineer", url="https://x/1",
                location="Remote - US", workplace="Remote", published=NOW - timedelta(hours=1), comp=SAL,
                text="Build integrations with customers. 3+ years of experience.", company="Acme")
    base.update(kw)
    return Posting(**base)


def ctx(**kw):
    base = dict(cfg=CFG, flags=MasterFlags(False, None), now=NOW, seen=Seen(True, NOW, 0, None, False),
                in_cooldown=False, identical_reqs=1)
    base.update(kw)
    return RuleContext(**base)


class EvaluateTest(unittest.TestCase):
    def test_reasons_in_order(self):
        cases = [
            ("no_lane", P(title="Office Manager"), ctx()),
            ("blocklist", P(company="Tidewater Labs", board="tidewaterlabs"), ctx()),
            ("level", P(title="Principal Implementation Engineer"), ctx()),
            ("years", P(text="You bring 9+ years of experience."), ctx()),
            ("location", P(location="Denver, CO", workplace="OnSite"), ctx()),  # a US city that isn't on the list
            ("lane_b_held", P(title="Solutions Engineer"), ctx()),
            ("cooldown", P(), ctx(in_cooldown=True)),
            ("no_salary", P(comp=[], text="Competitive pay. 3+ years of experience."), ctx()),
            ("leetcode", P(title="Forward Deployed Engineer", text="We use a HackerRank assessment."), ctx()),
            ("ghost_hard:talent_pool", P(title="Talent Pool: Implementation Engineer"), ctx()),
            ("duplicate", P(), ctx(seen=Seen(True, NOW, 0, "ashby:acme:0", False))),
            ("ghost_score", P(published=NOW - timedelta(days=35)), ctx(seen=Seen(True, NOW, 1, None, False))),
            ("", P(), ctx()),
        ]
        for want, p, c in cases:
            with self.subTest(want=want):
                d = evaluate(p, c)
                self.assertEqual(d.reason, want)
                self.assertEqual(d.keep, want == "")

    def test_reach_alert_never_kept(self):
        d = evaluate(P(ats="greenhouse", board="kestrel", company="Kestrel", title="Applied AI Architect, Startups",
                       location="New York, NY", workplace=""), ctx())
        self.assertEqual((d.keep, d.alert, d.reason), (False, True, "reach_alert"))

    def test_reach_titles_without_lane_alert(self):
        d = evaluate(P(ats="greenhouse", board="kestrel", company="Kestrel", title="Technical Deployment Lead",
                       location="New York City, NY", workplace=""), ctx())
        self.assertEqual(d.reason, "reach_alert")

    def test_reach_skips(self):
        for title, loc in [("Staff Applied AI Engineer", "San Francisco, CA"), ("Applied AI Engineer", "London, UK"),
                           ("Recruiter", "New York, NY")]:
            with self.subTest(title=title, loc=loc):
                d = evaluate(P(ats="greenhouse", board="kestrel", company="Kestrel", title=title, location=loc,
                               workplace=""), ctx())
                self.assertEqual((d.reason, d.alert), ("reach_skip", False))

    def test_lane_b_held_until_flag(self):
        self.assertTrue(evaluate(P(title="Solutions Engineer"), ctx(flags=MasterFlags(True, None))).keep)

    def test_senior_in_the_title_never_drops_a_job_by_itself(self):
        self.assertTrue(evaluate(P(title="Senior Implementation Engineer"), ctx()).keep)
        self.assertTrue(evaluate(P(title="Senior Analytics Engineer"), ctx()).keep)
        six = "Requires 6+ years of experience."
        self.assertTrue(evaluate(P(title="Senior Implementation Engineer", text=six), ctx()).keep)
        self.assertTrue(evaluate(P(title="Senior Forward Deployed Engineer", text=six), ctx()).keep)
        self.assertEqual(evaluate(P(title="Senior Forward Deployed Engineer", text="10+ years of experience."), ctx()).reason, "years")

    def test_a_role_sent_by_hand_is_dropped_and_the_companys_others_are_not(self):
        c = ctx()
        c.cfg = dataclasses.replace(c.cfg, applied_by_hand=({"company": "Mindful Co", "title": "Forward Deployed Engineer"},))
        self.assertEqual(evaluate(P(company="Mindful Co", title="Forward Deployed Engineer"), c).reason, "applied_by_hand")
        self.assertTrue(evaluate(P(company="Mindful Co", title="Implementation Engineer"), c).keep)
        self.assertTrue(evaluate(P(company="Other Co", title="Forward Deployed Engineer"), c).keep)

    def test_staff_titles_and_eight_years_are_left_to_the_verdict(self):
        eight = "Requires 8+ years of experience."
        self.assertTrue(evaluate(P(title="Staff Forward Deployed Engineer", text=eight), ctx()).keep)
        self.assertTrue(evaluate(P(title="Member of Technical Staff, Forward Deployed Engineer"), ctx()).keep)
        self.assertEqual(evaluate(P(title="Staff Analytics Engineer", text="9+ years of experience."), ctx()).reason, "years")
        for title in ("Principal Analytics Engineer", "Director, Implementation Engineer"):
            self.assertFalse(evaluate(P(title=title), ctx()).keep, title)

    def test_salary_floor_lifts_no_salary(self):
        p = P(comp=[], text="Competitive pay. 3+ years of experience.")
        self.assertTrue(evaluate(p, ctx(flags=MasterFlags(False, 130000))).keep)

    def test_a_floor_still_drops_pay_posted_hourly_or_in_another_currency(self):
        floor = ctx(flags=MasterFlags(False, 130000))
        hourly = [{"compensationType": "Salary", "interval": "1 HOUR", "currencyCode": "USD", "minValue": 60, "maxValue": 80}]
        eur = [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "EUR", "minValue": 90000, "maxValue": 120000}]
        for p in (P(comp=hourly), P(comp=eur), P(comp=[], text="Pay: $45 - $55 per hour. 3+ years of experience."),
                  P(comp=[], text="Pay: $45.00-$55.00/hr. 3+ years of experience."),
                  P(comp=[], text="Salary: £60,000 - £75,000. 3+ years of experience."),
                  P(comp=[], text="Salary: CA$90,000 - CA$110,000. 3+ years of experience.")):
            self.assertEqual(evaluate(p, floor).reason, "pay_not_annual_usd", p.comp or p.text)
            self.assertEqual(evaluate(p, ctx()).reason, "no_salary")  # with no floor, as before
        both = P(comp=[], text="Base salary $120,000 - $150,000, or $60 - $70 per hour for contractors. 3+ years.")
        self.assertTrue(evaluate(both, floor).keep)  # an annual USD range is posted too


class PrecheckTest(unittest.TestCase):
    def test_precheck(self):
        f = MasterFlags(False, None)
        self.assertTrue(precheck("Implementation Engineer", "Remote - US", "Remote", CFG, f))
        self.assertFalse(precheck("Office Manager", "Remote - US", "Remote", CFG, f))
        self.assertFalse(precheck("Implementation Engineer", "Denver, CO", "OnSite", CFG, f))
        self.assertTrue(precheck("Implementation Engineer", "Austin, TX", "OnSite", CFG, f))  # a relocation city
        self.assertTrue(precheck("Staff Implementation Engineer", "Remote - US", "Remote", CFG, f))
        self.assertFalse(precheck("Principal Implementation Engineer", "Remote - US", "Remote", CFG, f))
        self.assertFalse(precheck("Solutions Engineer", "Remote - US", "Remote", CFG, f))
        self.assertTrue(precheck("Solutions Architect", "Remote - US", "Remote", CFG, f))


class RankTest(unittest.TestCase):
    def r(self, p=None, lane="A", loc="remote", ghost=0, interview=None):
        return rank(p or P(), lane, loc, ghost, interview, NOW, CFG)

    def test_rank_orders(self):
        self.assertGreater(self.r(P(published=NOW - timedelta(hours=1))), self.r(P(published=NOW - timedelta(hours=30))))
        self.assertGreater(self.r(loc="remote"), self.r(loc="nyc"))
        self.assertGreater(self.r(loc="nyc"), self.r(loc="la"))
        self.assertGreater(self.r(ghost=0), self.r(ghost=30))
        self.assertGreater(self.r(interview="practical"), self.r(interview=None))

    def test_small_companies_rank_higher(self):
        r = lambda size: rank(P(), "A", "remote", 0, None, NOW, CFG, size)
        self.assertEqual(r("small") - r(None), 15)
        self.assertEqual(r("mid") - r(None), 5)
        self.assertEqual(r("large"), r(None))  # big names aren't pushed down, only not boosted


if __name__ == "__main__":
    unittest.main()
