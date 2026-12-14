import unittest
from types import SimpleNamespace
from career_filters import Posting, assess, pay_ranges

OPTIONS = SimpleNamespace(min_base=110000, preferred_base=140000, target_comp=200000, max_travel=75)

class CareerFilterTests(unittest.TestCase):
    def check(self, text="", company=""):
        return assess(Posting(company=company, description=text), OPTIONS)

    def test_unknown_retained(self):
        self.assertFalse(self.check().rejected)

    def test_low_base(self):
        self.assertTrue(self.check("Base salary: $80,000 - $100,000").rejected)

    def test_range_reaches_floor(self):
        self.assertFalse(self.check("Base salary: $90k - $150k").rejected)

    def test_ote_not_base(self):
        d = self.check("OTE: $200,000 - $250,000")
        self.assertFalse(d.rejected)
        self.assertGreaterEqual(d.score, 5)

    def test_hourly_not_annual(self):
        self.assertEqual(pay_ranges("Base salary: $55/hr"), [])

    def test_starting_at(self):
        self.assertFalse(self.check("Base salary starting at $100,000").rejected)

    def test_travel(self):
        self.assertTrue(self.check("Travel: up to 90%").rejected)
        self.assertFalse(self.check("Up to 75% travel").rejected)

    def test_preferred_company(self):
        self.assertGreater(self.check(company="Verkada").score, 0)

    def test_experience_stretch_stays(self):
        self.assertFalse(self.check("8+ years of relevant experience").rejected)

    def test_degree_stretch_stays(self):
        self.assertFalse(self.check("Bachelor's degree required").rejected)

    def test_preferred_base(self):
        self.assertGreaterEqual(self.check("Base salary: $150k to $175k").score, 4)

if __name__ == "__main__":
    unittest.main()
