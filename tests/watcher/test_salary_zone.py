"""range_for: the posted pay range for the place the user applies from (on a zoned posting, a remote role uses the
home city's zone, a city role that city's zone)."""
import unittest

from watcher.models import Posting
from watcher.salary import posted_range, range_for

# Greenhouse pay_input_ranges as the poller keeps them; titles as one real zoned posting wrote them, made-up amounts.
ZONES = [
    {"min_cents": 15000000, "max_cents": 28000000, "currency_type": "USD",
     "title": "Zone 1: San Francisco Bay Area, New York City Boroughs"},
    {"min_cents": 14000000, "max_cents": 26000000, "currency_type": "USD",
     "title": "Zone 2: Washington, California (excluding San Francisco Bay Area)"},
    {"min_cents": 13000000, "max_cents": 23000000, "currency_type": "USD",
     "title": "Zone 3: Texas, Illinois, North Carolina, Colorado, Massachusetts, Pennsylvania, Virginia, Oregon, Nevada, "
              "Hawaii, New York (excluding NYC boroughs); Sales roles located in Georgia, Ohio, and Arizona"},
    {"min_cents": 11000000, "max_cents": 20000000, "currency_type": "USD", "title": "Zone 4: All other US locations"},
]


def P(comp=None, text=None, ats="greenhouse"):
    return Posting(ats=ats, board="b", job_id="1", title="t", url="u", location="", workplace="",
                   published=None, comp=comp or [], text=text, company="C")


class ZoneTest(unittest.TestCase):
    def test_remote_uses_the_home_city_zone(self):
        r = range_for(P(ZONES), "remote")
        self.assertEqual((r.lo, r.hi), (130000, 230000))
        self.assertTrue(r.label.startswith("Zone 3: Texas"))
        self.assertEqual(r.choices, 4)

    def test_nyc_is_the_city_zone_not_the_state_outside_it(self):
        # Zone 3 names "New York (excluding NYC boroughs)": the state outside the city, so it can't win for NYC,
        # whatever order the zones come in.
        for comp in (ZONES, ZONES[::-1]):
            self.assertEqual(range_for(P(comp), "nyc").hi, 280000)

    def test_sf_and_la_and_a_city_no_zone_names(self):
        self.assertEqual(range_for(P(ZONES), "sf").hi, 280000)
        self.assertEqual(range_for(P(ZONES), "la").hi, 260000)  # California, excluding the Bay Area
        self.assertEqual(range_for(P(ZONES[::-1]), "la").hi, 260000)
        self.assertEqual(range_for(P(ZONES), "miami").hi, 200000)  # "All other US locations"

    def test_one_range_is_the_posted_range(self):
        comp = [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 120000, "maxValue": 145000}]
        r = range_for(P(comp, ats="ashby"), "remote")
        self.assertEqual((r.lo, r.hi, r.label, r.choices), (120000, 145000, None, 1))
        self.assertIsNone(range_for(P(text="Competitive salary."), "remote"))

    def test_zones_in_the_text(self):
        text = ("Pay by location.\nZone A: San Francisco, New York City: $150,000 – $200,000 USD\n"
                "Zone B: Austin, TX; Denver, CO: $130,000 – $175,000 USD\nZone C: everywhere else: $110,000 – $150,000 USD")
        self.assertEqual(range_for(P(text=text, ats="ashby"), "remote").hi, 175000)  # the home state, by its TX
        self.assertEqual(range_for(P(text=text, ats="ashby"), "nyc").hi, 200000)
        self.assertEqual(range_for(P(text=text, ats="ashby"), "chicago").hi, 150000)

    def test_text_zones_beat_one_structured_summary(self):
        # Ashby keeps one summary range spanning every tier; the tiers themselves are only in the text.
        comp = [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 110000, "maxValue": 200000}]
        text = "Tier 1 (NYC, SF): $160,000 – $200,000\nTier 2 (Colorado, Florida, Georgia): $110,000 – $150,000"
        r = range_for(P(comp, text, ats="ashby"), "remote")
        self.assertEqual((r.hi, r.choices), (150000, 2))

    def test_several_ranges_none_naming_the_place_keep_the_first_and_say_so(self):
        text = "Level II: $120,000 – $140,000\nLevel III: $140,000 – $170,000"
        r = range_for(P(text=text, ats="ashby"), "remote")
        self.assertEqual((r.lo, r.hi, r.label, r.choices), (120000, 140000, None, 2))
        self.assertEqual((r.lo, r.hi), posted_range(P(text=text, ats="ashby")))

    def test_zones_written_with_non_breaking_spaces(self):
        # One real Ashby board writes its pay line with \xa0 between words, and keeps a summary range above both.
        comp = [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 195000, "maxValue": 363000}]
        text = ("For\xa0candidates\xa0located\xa0in NYC or\xa0SF,\xa0 the\xa0pay\xa0range\xa0for\xa0this\xa0role\xa0is\xa0$167,000\xa0-\xa0"
                "$220,000.\xa0 For\xa0candidates\xa0located\xa0in\xa0all\xa0other\xa0locations,\xa0the\xa0pay\xa0range\xa0for\xa0this"
                "\xa0role\xa0is\xa0$150,000-$206,000.\n\nBENEFITS")
        r = range_for(P(comp, text, ats="ashby"), "remote")
        self.assertEqual((r.hi, r.label), (206000, "For candidates located in all other locations, the pay range for this role is"))
        self.assertEqual(range_for(P(comp, text, ats="ashby"), "nyc").hi, 220000)

    def test_an_ote_range_is_not_a_second_choice(self):
        text = ("Base salary is $140,000 – $200,000 annually. OTE (on-target earnings, base plus variable) is "
                "$170,000 – $350,000.")
        self.assertEqual(range_for(P(text=text, ats="ashby"), "remote"), (140000, 200000, None, 1))

    def test_remote_in_prose_does_not_pick_a_range(self):
        text = "Senior: $150,000 – $170,000\nStaff (remote eligible): $180,000 – $210,000"
        self.assertEqual(range_for(P(text=text, ats="ashby"), "remote"), (150000, 170000, None, 2))

    def test_titled_structured_zones_are_final(self):
        # The zones are the posting's own answer; a stray place in the text doesn't override them.
        comp = [{"min_cents": 15000000, "max_cents": 18000000, "currency_type": "USD", "title": "Zone A: California"},
                {"min_cents": 13000000, "max_cents": 16000000, "currency_type": "USD", "title": "Zone B: Washington"}]
        text = "Austin, TX: $100,000 – $120,000\nElsewhere: $90,000 – $110,000"
        self.assertEqual(range_for(P(comp, text), "remote"), (150000, 180000, None, 2))

    def test_untitled_structured_ranges_keep_the_first(self):
        comp = [{"min_cents": 15000000, "max_cents": 18000000, "currency_type": "USD"},
                {"min_cents": 12000000, "max_cents": 14000000, "currency_type": "USD"}]
        r = range_for(P(comp), "remote")
        self.assertEqual((r.hi, r.label, r.choices), (180000, None, 2))


if __name__ == "__main__":
    unittest.main()
