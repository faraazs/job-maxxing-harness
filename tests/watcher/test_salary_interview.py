import unittest

from watcher.interview import interview_signal
from watcher.models import Posting
from watcher.salary import posted_range


def P(comp=None, text=None, ats="ashby"):
    return Posting(ats=ats, board="b", job_id="1", title="t", url="u", location="", workplace="",
                   published=None, comp=comp or [], text=text, company="C")


class SalaryTest(unittest.TestCase):
    def test_ashby_salary_component(self):
        comp = [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 120000, "maxValue": 145000}]
        self.assertEqual(posted_range(P(comp)), (120000, 145000))

    def test_lever_salary_range(self):
        self.assertEqual(posted_range(P([{"min": 130000, "max": 160000, "currency": "USD", "interval": "per-year-salary"}], ats="lever")),
                         (130000, 160000))

    def test_greenhouse_pay_ranges_in_cents(self):
        self.assertEqual(posted_range(P([{"min_cents": 15000000, "max_cents": 18000000, "currency_type": "USD"}], ats="greenhouse")),
                         (150000, 180000))

    def test_hourly_ignored(self):
        self.assertIsNone(posted_range(P([{"compensationType": "Salary", "interval": "1 HOUR", "currencyCode": "USD", "minValue": 40, "maxValue": 60}])))

    def test_text_range_k(self):
        self.assertEqual(posted_range(P(text="The base pay is $120K – $145K plus equity.")), (120000, 145000))
        self.assertEqual(posted_range(P(text="Salary: $130,000 - $150,000 USD")), (130000, 150000))

    def test_no_range(self):
        self.assertIsNone(posted_range(P(text="Competitive salary and equity.")))


class InterviewTest(unittest.TestCase):
    def test_leetcode_named(self):
        self.assertEqual(interview_signal("Our process includes a HackerRank assessment."), "leetcode")
        self.assertEqual(interview_signal("Expect a data structures and algorithms round."), "leetcode")

    def test_negated(self):
        self.assertEqual(interview_signal("No LeetCode, a take-home instead."), "practical")

    def test_practical(self):
        self.assertEqual(interview_signal("You'll do a paid work trial with the team."), "practical")

    def test_silent(self):
        self.assertIsNone(interview_signal("We value curiosity and ownership."))


if __name__ == "__main__":
    unittest.main()
