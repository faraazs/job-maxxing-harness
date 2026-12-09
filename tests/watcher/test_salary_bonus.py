"""salary_answer: when the posting says its range is total pay (base plus bonus, or OTE), the form's desired base
salary is the top less an assumed 10% bonus. A base range stays as posted. Wordings follow real postings; the amounts are made up."""
import unittest

from watcher.salary import bonus_included, salary_answer

TTC = ("For this role, the compensation range below reflects the expected total target compensation (TTC), inclusive "
       "of base pay and a competitive performance-based bonus. For roles with a commission plan, the compensation "
       "range represents On Target Earnings (OTE), which includes base salary plus variable commission. "
       "U.S. Geographic Zones & Compensation Ranges (TTC / OTE) Zone 1: San Francisco Bay Area $150,000 — $280,000 USD")


class BonusIncludedTest(unittest.TestCase):
    def test_a_range_that_reflects_total_target_compensation(self):
        self.assertTrue(bonus_included(TTC))

    def test_a_range_followed_by_ote(self):
        self.assertTrue(bonus_included("Compensation is $200,000 to $250,000 OTE (on-target earnings, base plus "
                                       "variable), plus equity."))

    def test_ote_then_the_figures(self):
        self.assertTrue(bonus_included("OTE is $150,000 to $170,000, including base salary and variable compensation."))

    def test_a_base_salary_range_is_base(self):
        self.assertFalse(bonus_included("The base salary range for this role is $150K – $250K, depending on experience. "
                                        "In addition to base compensation, this role is eligible for meaningful equity."))
        self.assertFalse(bonus_included("Salary Range: $125,000 - $155,000 a year The stated compensation range reflects "
                                        "only the targeted base salary range and excludes additional benefits."))

    def test_base_and_total_both_listed_is_base(self):
        # The pick is the base range, so it stays as posted.
        self.assertFalse(bonus_included("Base salary: $200,000–$300,000 USD - Target bonus: 15% - Total target "
                                        "compensation: $230,000–$345,000 USD"))
        self.assertFalse(bonus_included("Base salary is $140,000 to $200,000 annually. OTE (on-target earnings, base "
                                        "plus variable) is $170,000 to $350,000, with uncapped commission."))

    def test_a_base_range_with_the_ote_beside_it_is_base(self):
        self.assertFalse(bonus_included("The salary range for this role is $60,000 - $70,000 (OTE $90,000 - $100,000)."))
        self.assertFalse(bonus_included("The salary range for this role is $90,000 - $100,000 ($120,000–$140,000 OTE)."))
        self.assertFalse(bonus_included("Compensation range for this role is a $90,000-$100,000 base range and a OTE of "
                                        "$120,000-$140,000 depending upon experience."))
        self.assertFalse(bonus_included("The estimated annual cash salary for this role is $120,000-$140,000 with total "
                                        "OTE $200,000-$240,000"))

    def test_ote_only_for_sales_roles_leaves_other_roles_as_base(self):
        text = ("The annual compensation range for this role is listed below. For sales roles, the range provided is "
                "the role's On Target Earnings (\"OTE\") range, meaning that the range includes both the sales "
                "commissions/sales bonuses target and annual base salary for the role. Annual Salary: $150,000 - $180,000 USD")
        self.assertFalse(bonus_included(text))

    def test_unconditional_ote_and_on_target_wording_counts(self):
        self.assertTrue(bonus_included("For this role, the range provided is the role's On Target Earnings (\"OTE\") range, "
                                       "meaning that the range includes the sales commission. Pay: $150,000 - $180,000"))
        self.assertTrue(bonus_included("For roles based in New York, NY, the estimated range for total on-target earnings "
                                       "(including base salary and on-target incentive pay) for this role is $150,000 - "
                                       "$180,000 per year."))
        self.assertTrue(bonus_included("Salary range: $100,000 - $120,000 OTE (80/20 split)."))

    def test_total_compensation_that_names_a_bonus_counts(self):
        # The user's rule (2026-11-24): "if there's a bonus mentioned, then we can assume 10%".
        self.assertTrue(bonus_included("COMPENSATION - $150,000-$180,000 total compensation including base salary, "
                                       "bonus, equity (competitive compensation based on experience)"))
        self.assertTrue(bonus_included("The total compensation range, inclusive of base salary and target bonus, is "
                                       "$150,000 - $180,000."))

    def test_a_long_on_target_sentence_still_reaches_its_figures(self):
        self.assertTrue(bonus_included("The estimated range for total on target earnings (including base salary and on "
                                       "target incentive pay) for candidates in the San Francisco Bay Area for this role "
                                       "is $150,000- $180,000per year."))

    def test_on_target_expectations_counts(self):
        self.assertTrue(bonus_included("On-Target Expectations (Plus Equity) $150,000- $180,000 USD Total compensation "
                                       "also includes meaningful equity."))

    def test_a_package_that_lists_a_bonus_is_not_the_range(self):
        self.assertFalse(bonus_included("Salary: $150,000 - $180,000. Our total compensation package is designed to be "
                                        "competitive and includes base salary, commission, equity, and benefits."))
        self.assertFalse(bonus_included("Pay: $150,000 - $180,000. Total compensation for this role also includes "
                                        "meaningful equity, along with a competitive salary."))
        self.assertFalse(bonus_included("The pay range is $120,000 - $150,000 base salary, and total compensation "
                                        "includes an annual bonus."))

    def test_total_compensation_that_leaves_out_a_bonus_is_not_total_pay(self):
        self.assertFalse(bonus_included("Total compensation range does not include bonus or equity: $150,000 - $180,000."))
        self.assertFalse(bonus_included("The total pay range, which doesn't include commission, is $150,000 - $180,000."))

    def test_ote_or_a_bonus_without_figures_does_not_count(self):
        self.assertFalse(bonus_included("Competitive salary and OTE, meaningful equity, and full benefits. "
                                        "The range is $150,000 - $180,000."))
        self.assertFalse(bonus_included("The pay range is $120,000 - $150,000. This role is eligible for an annual bonus."))
        self.assertFalse(bonus_included("Our compensation structure for this role includes competitive base salary, "
                                        "generous equity, and commission. Pay: $120,000 - $150,000."))
        self.assertFalse(bonus_included(None))


class SalaryAnswerTest(unittest.TestCase):
    def test_total_pay_takes_off_ten_percent_rounded_up_to_the_thousand(self):
        self.assertEqual(salary_answer(110000, TTC), 100000)
        self.assertEqual(salary_answer(272520, TTC), 248000)  # 247,745.45 rounds up

    def test_a_base_range_keeps_its_top(self):
        self.assertEqual(salary_answer(150000, "The base salary range is $120,000 - $150,000."), 150000)
        self.assertEqual(salary_answer(150000, None), 150000)

    def test_no_range_is_none(self):
        self.assertIsNone(salary_answer(None, TTC))


if __name__ == "__main__":
    unittest.main()
