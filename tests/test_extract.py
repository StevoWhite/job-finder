import unittest

from jobfinder.extract import degree_required, find_pay, find_years, has_odd_hours
from jobfinder.models import Pay


class PayTests(unittest.TestCase):
    CASES = {
        "Annual Base Salary$105,910\u2014$160,200 USDTotal Rewards": Pay(105_910, 160_200),
        "Estimated annual salary of $166,000 - $208,000. Equity": Pay(166_000, 208_000),
        "annual salary of $245,000.00 - $305,000.00.": Pay(245_000, 305_000),
        "range is $171,000/yr to $217,000/yr in Denver": Pay(171_000, 217_000),
        "US Pay Range (OTE) $150,000\u2014$200,000 USD": Pay(150_000, 200_000, True),
        "salary of $150,000 to $220,000 OTE, Base": Pay(150_000, 220_000, True),
        "We pay $72-90k a year": Pay(72_000, 90_000),
        "Salary: $80K to $95K": Pay(80_000, 95_000),
        "Pay: $32.00 - $36.00 per hour": Pay(66_560, 74_880),
        "Base salary: $85,000 per year": Pay(85_000, 85_000),
        "Salary up to $120,000": Pay(None, 120_000),
        "Zone 1 $180,000 - $247,500 USD\nZone 2 $160,000 - $220,000 USD": Pay(160_000, 247_500),
        "Base $100,000 - $120,000. With commission OTE $150,000 - $180,000": Pay(100_000, 120_000),
        # Not US pay at all:
        "Annual Base Salary$110,500\u2014$130,000 CADTotal": None,
        "Pay is CA$90,000 - CA$110,000": None,
        "We match up to $2000 for donations": None,
        "a $3B+ profitable leader": None,
        "grew from $20M to $100M ARR": None,
        "a $20,000 - $30,000 sign-on bonus": None,
        "$1,000 to $2,000 stipend": None,
        "Competitive salary": None,
    }

    def test_cases(self):
        for text, expected in self.CASES.items():
            with self.subTest(text):
                self.assertEqual(find_pay(text), expected)


class YearsTests(unittest.TestCase):
    CASES = {
        "4+ years in offensive security": 4,
        "1-3 years of hands-on experience in IT": 1,
        "8 - 12 years of experience with 3 years in management": 8,
        "5\u201312+ years of experience in backend development": 5,
        "Minimum of 2-3 years of relevant experience": 2,
        "At least three (3) years of experience": 3,
        "You have a total of 1.5+ years of experience": 1,
        "2+ years with NodeJS\n3+ years in Python": 3,
        "We'd love to hear from you if you have:\n5+ years of software experience": 5,
        "Nice to have:\n8+ years of experience with Rust": None,
        "Nice to have\n8+ years of Rust experience\nRequirements\n2+ years of experience": 2,
        "4+ years of experience with Go is a plus.": None,
        "For 10 years, Scale has provided data": None,
        "We have 10+ years of experience serving banks": None,
        "Must be 18 years of age": None,
        "Fast paced team": None,
    }

    def test_cases(self):
        for text, expected in self.CASES.items():
            with self.subTest(text):
                self.assertEqual(find_years(text), expected)


class DegreeTests(unittest.TestCase):
    REQUIRED = [
        "Bachelor's degree in Electrical Engineering",
        "BA / MS degree in Computer Science, Statistics, or a related discipline.",
        "4-year degree from an accredited university",
        "Bachelor\u2019s or Master\u2019s degree in Computer Science or equivalent field",
    ]
    FLEXIBLE = [
        "Bachelor's Degree or equivalent in relevant work experience.",
        "Bachelor\u2019s degree in Computer Science/Engineering or equivalent practical expertise and experience",
        "Bachelor\u2019s degree or an equivalent combination of education, training, and/or experience",
        "This position requires either equivalent practical experience or a Bachelor\u2019s degree in a related field.",
        "Bachelor's degree in Business, Finance, or a related field preferred.",
        "Operates with a high degree of independence",
        "High school diploma or associate's degree",
        "Preferred Qualifications\nMaster's degree in Statistics",
    ]

    def test_required(self):
        for text in self.REQUIRED:
            with self.subTest(text):
                self.assertTrue(degree_required(text))

    def test_flexible(self):
        for text in self.FLEXIBLE:
            with self.subTest(text):
                self.assertFalse(degree_required(text))


class HoursTests(unittest.TestCase):
    def test_shifts(self):
        self.assertTrue(has_odd_hours("This is a rotating shift"))
        self.assertTrue(has_odd_hours("Night and weekend shifts"))
        self.assertFalse(has_odd_hours("Monday to Friday. We are not an overnight success."))


if __name__ == "__main__":
    unittest.main()
