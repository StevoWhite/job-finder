import dataclasses
import unittest
from pathlib import Path

from jobfinder.models import Job, Pay, Result, Verdict
from jobfinder.rules import decide, load_toml, remove_duplicates, simplify, simplify_title

RULES = load_toml(Path(__file__).parent.parent / "rules.toml")
MEETS, ASK, SKIP = Verdict.MEETS, Verdict.ASK, Verdict.SKIP

GOOD = Job("ashby", "x", "1", "Example", "Software Engineer", "https://example.com", ["United States"],
           "2+ years of experience", workplace="remote", employment_type="FullTime", pay=Pay(90_000, 120_000))


def job(**changes):
    return dataclasses.replace(GOOD, **changes)


class RuleTests(unittest.TestCase):
    def check(self, expected, **changes):
        with self.subTest(**changes):
            decision = decide(job(**changes), RULES)
            self.assertEqual(decision.verdict, expected, decision.reasons)
            self.assertTrue(decision.reasons)
            return decision

    def test_a_good_job_passes(self):
        self.check(MEETS)

    def test_tracks(self):
        tracks = {
            "Software Engineer II, Backend": 1, "Engineer, Machine Learning": 1, "Forward Deployed Engineer": 1,
            "Member of Technical Staff": 1, "Help Desk Technician": 3, "Systems Administrator": 3,
            "Engineering Manager": 0, "Manager, IT Support": 0, "Account Executive": 0, "Technical Recruiter, AI": 0,
            "Electrical Engineer, AI Datacenters": 0, "Commercial Legal Specialist, Technical AI Implementation": 0,
        }
        for title, expected in tracks.items():
            with self.subTest(title):
                self.assertEqual(decide(job(title=title), RULES).track, expected)

    def test_bridge_needs_code(self):
        self.assertEqual(decide(job(title="Support Engineer", text="Write Python"), RULES).track, 2)
        self.assertEqual(decide(job(title="Support Engineer", text="Answer phones"), RULES).track, 3)

    def test_pay(self):
        self.check(MEETS, pay=Pay(80_000, 90_000))
        self.check(ASK, pay=None)
        self.check(ASK, pay=Pay(None, 100_000))
        self.check(SKIP, pay=Pay(None, 60_000))
        self.check(ASK, pay=Pay(90_000, 150_000, commission=True))
        atlanta = {"locations": ["Atlanta, GA"], "workplace": "hybrid"}
        self.check(ASK, pay=Pay(70_000, 95_000), **atlanta)
        self.check(SKIP, pay=Pay(70_000, 79_000), **atlanta)

    def test_stepping_stone(self):
        self.assertTrue(self.check(MEETS, pay=Pay(70_000, 78_000)).stepping_stone)
        self.assertTrue(self.check(ASK, pay=Pay(65_000, 69_000)).stepping_stone)
        self.check(SKIP, pay=Pay(64_999, 69_000))
        self.check(MEETS, pay=Pay(70_000, 78_000), title="Systems Administrator")
        self.check(ASK, pay=Pay(70_000, 78_000), title="Help Desk Technician")
        self.check(SKIP, pay=Pay(70_000, 78_000), text="This is a rotating shift")

    def test_experience(self):
        self.check(MEETS, text="3+ years of experience")
        self.check(ASK, text="4+ years of experience")
        self.check(ASK, text="5+ years of experience")
        self.check(SKIP, text="6+ years of experience")
        self.check(ASK, title="Senior Software Engineer", text="")
        self.check(MEETS, title="Senior Software Engineer")
        self.check(SKIP, title="Staff Software Engineer")
        self.check(MEETS, title="Member of Technical Staff")

    def test_employment(self):
        for kind in ("Contract", "Internship/Co-op", "Temporary", "Fixed Term: Full Time", "Full-time contract", "Part-time"):
            self.check(SKIP, employment_type=kind)
        for kind in ("Full-Time", "Employee: Full Time", "Regular", ""):
            self.check(MEETS, employment_type=kind)
        self.check(SKIP, title="Software Engineer (Contract)")
        self.check(MEETS, title="Smart Contract Software Engineer")

    def test_company_and_warnings(self):
        self.check(ASK, company="Example Corp")
        self.check(MEETS, company="Example Corporation")       # whole words only
        self.check(SKIP, text="Salary is paid in USDC")
        self.check(ASK, text="Your Social Security number is needed to apply")

    def test_skip_beats_ask(self):
        decision = self.check(SKIP, pay=None, text="9+ years of experience")
        self.assertEqual(decision.reasons, ["Asks for 9 years of experience"])

    def test_already_applied(self):
        applied = {(simplify("Example"), simplify_title("Software Engineer"))}
        self.assertEqual(decide(job(title="Software Engineer (Remote)"), RULES, applied).reasons, ["Already applied"])


class DuplicateTests(unittest.TestCase):
    def test_the_best_copy_is_kept(self):
        copies = [job(job_id="ny", locations=["New York, NY"], workplace="hybrid"),
                  job(job_id="atl", locations=["Atlanta, GA"], workplace="hybrid"),
                  job(job_id="other", title="Data Engineer")]
        kept = remove_duplicates([Result(copy, decide(copy, RULES)) for copy in copies])
        self.assertEqual(sorted(result.job.job_id for result in kept), ["atl", "other"])
        atlanta = next(result for result in kept if result.job.job_id == "atl")
        self.assertEqual([copy.job_id for copy in atlanta.duplicates], ["ny"])


if __name__ == "__main__":
    unittest.main()
