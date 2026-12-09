"""pay_estimate: a best guess at a role's pay when its posting gives none. The same company's postings for the same
lane and level first, then the market for that lane and level (one vote per company), then the lane at any level,
then the floor. The answer sits three-quarters up the range and never under the floor."""
import json
import unittest
from datetime import timedelta

from tests.watcher.test_main_api import NOW, fresh_db
from watcher import db, pay_estimate as pe
from watcher.models import Posting
from watcher.rules import Decision

FLOOR = 130000  # the fixture floor the other tests use, not the user's


def comp(lo, hi, title=None):
    c = {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": lo, "maxValue": hi}
    return [dict(c, title=title)] if title else [c]


class Fixture:
    def setUp(self):
        _, self.c = fresh_db()
        pe.clear_cache()
        self.n = 0

    def add(self, company, title="Implementation Engineer", lane="A", comp_=None, text=None, keep=True):
        self.n += 1
        p = Posting(ats="ashby", board=company, job_id=str(self.n), title=title, url=f"https://x/{self.n}",
                    location="Remote - US", workplace="Remote", published=NOW - timedelta(days=1), comp=comp_ or [],
                    text=text, company=company)
        db.upsert_posting(self.c, p, NOW, False)
        db.save_decision(self.c, p, Decision(keep, "" if keep else "years", lane, "remote", 0, 1.0, False), NOW)
        if text is not None:
            db.store_text(self.c, p.key, text, [], NOW)
        return p.key

    def job(self, company="target", title="Implementation Engineer", lane="A", loc_key="remote"):
        return {"key": "ashby:target:x", "company_key": company, "title": title, "lane": lane, "loc_key": loc_key}


class EstimateTest(Fixture, unittest.TestCase):
    def test_the_same_company_and_level_comes_first(self):
        self.add("target", comp_=comp(120000, 160000))
        for i in range(6):
            self.add(f"m{i}", comp_=comp(200000, 260000))
        e = pe.estimate(self.c, self.job(), FLOOR)
        self.assertEqual((e.basis, e.n, e.lo, e.hi, e.answer), ("company", 1, 120000, 160000, 150000))

    def test_the_market_takes_one_vote_per_company(self):
        for i in range(3):
            self.add(f"m{i}", comp_=comp(140000, 180000))
        for _ in range(20):  # one company with many reqs doesn't outvote the others
            self.add("big", comp_=comp(300000, 400000))
        self.assertEqual(pe.estimate(self.c, self.job(), FLOOR).basis, "floor")  # 4 companies; 5 are needed
        pe.clear_cache()
        self.add("m3", comp_=comp(140000, 180000))
        e = pe.estimate(self.c, self.job(), FLOOR)
        self.assertEqual((e.basis, e.n, e.lo, e.hi, e.answer), ("market", 5, 140000, 180000, 170000))

    def test_other_lanes_and_levels_dont_count(self):
        for i in range(6):
            self.add(f"e{i}", title="Analytics Engineer", lane="E", comp_=comp(200000, 240000))
            self.add(f"s{i}", title="Senior Implementation Engineer", comp_=comp(170000, 210000))
        for i in range(5):
            self.add(f"m{i}", comp_=comp(130000, 170000))
        e = pe.estimate(self.c, self.job(), FLOOR)
        self.assertEqual((e.basis, e.lo, e.hi), ("market", 130000, 170000))

    def test_the_lane_at_any_level_when_the_level_is_thin(self):
        for i in range(5):
            self.add(f"s{i}", title="Senior Implementation Engineer", comp_=comp(150000, 190000))
        e = pe.estimate(self.c, self.job(), FLOOR)
        self.assertEqual((e.basis, e.n, e.answer), ("lane", 5, 180000))

    def test_the_floor_when_nothing_comparable_posts_pay(self):
        self.add("m0", comp_=comp(150000, 190000))
        self.add("m1", text="Competitive pay.")
        e = pe.estimate(self.c, self.job(), FLOOR)
        self.assertEqual((e.basis, e.n, e.lo, e.hi, e.answer), ("floor", 0, None, None, FLOOR))

    def test_never_under_the_floor(self):
        self.add("target", comp_=comp(90000, 110000))
        e = pe.estimate(self.c, self.job(), FLOOR)
        self.assertEqual((e.basis, e.answer), ("company", FLOOR))

    def test_the_answer_rounds_up_to_the_thousand(self):
        self.add("target", comp_=comp(131000, 172500))
        self.assertEqual(pe.estimate(self.c, self.job(), FLOOR).answer, 163000)  # 162,125

    def test_a_zoned_comparable_gives_the_zone_for_where_the_user_applies_from(self):
        zones = comp(180000, 240000, "Zone 1: San Francisco Bay Area") + comp(140000, 190000, "Zone 3: Colorado, Illinois")
        self.add("target", comp_=zones)
        e = pe.estimate(self.c, self.job(), FLOOR)
        self.assertEqual((e.lo, e.hi), (140000, 190000))

    def test_ranges_in_stored_text_count_and_total_pay_comes_off_ten_percent(self):
        self.add("target", text="The base salary range for this role is $120,000 - $160,000.")
        self.assertEqual(pe.estimate(self.c, self.job(), FLOOR).hi, 160000)
        pe.clear_cache()
        _, self.c = fresh_db()
        self.add("target", text="This range reflects total target compensation (TTC), inclusive of base and bonus: "
                                "$132,000 - $176,000.")
        e = pe.estimate(self.c, self.job(), FLOOR)
        self.assertEqual((e.lo, e.hi), (120000, 160000))

    def test_hourly_and_non_usd_comparables_dont_count(self):
        hourly = [{"compensationType": "Salary", "interval": "1 HOUR", "currencyCode": "USD", "minValue": 60, "maxValue": 80}]
        eur = [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "EUR", "minValue": 90000, "maxValue": 120000}]
        self.add("target", comp_=hourly)
        self.add("target", comp_=eur)
        self.assertEqual(pe.estimate(self.c, self.job(), FLOOR).basis, "floor")

    def test_no_estimate_without_a_floor(self):
        self.assertIsNone(pe.estimate(self.c, self.job(), None))

    def test_the_market_is_cached_until_cleared(self):
        for i in range(5):
            self.add(f"m{i}", comp_=comp(140000, 180000))
        self.assertEqual(pe.estimate(self.c, self.job(), FLOOR).basis, "market")
        self.c.execute("DELETE FROM postings")
        self.assertEqual(pe.estimate(self.c, self.job(), FLOOR).basis, "market")
        pe.clear_cache()
        self.assertEqual(pe.estimate(self.c, self.job(), FLOOR).basis, "floor")


if __name__ == "__main__":
    unittest.main()
