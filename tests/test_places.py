import unittest
from pathlib import Path

from jobfinder.models import Job, Verdict
from jobfinder.places import judge_location, split_places
from jobfinder.rules import load_toml

RULES = load_toml(Path(__file__).parent.parent / "rules.toml")
MEETS, ASK, SKIP = Verdict.MEETS, Verdict.ASK, Verdict.SKIP


def judge(*locations, workplace=None, text="", country=""):
    job = Job("ashby", "x", "1", "X", "Software Engineer", "https://example.com", list(locations), text,
              workplace=workplace, country=country)
    return judge_location(job, RULES).verdict


class SplitTests(unittest.TestCase):
    def test_splitting(self):
        cases = {
            "Austin, TX, United States": ["Austin, TX, United States"],
            "Remote - FL; Remote - GA": ["Remote - FL", "Remote - GA"],
            "San Francisco, CA or Remote (U.S.)": ["San Francisco, CA", "Remote (U.S.)"],
            "San Francisco, New York City, US-Remote": ["San Francisco", "New York City", "US-Remote"],
            "United States, Remote": ["United States, Remote"],
            "Remote, Canada; Remote, United States": ["Remote, Canada", "Remote, United States"],
            "": [""],
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(split_places(text), expected)


class LocationTests(unittest.TestCase):
    def check(self, expected, *locations, **details):
        with self.subTest(locations=locations, **details):
            self.assertEqual(judge(*locations, **details), expected)

    def test_place_names_that_say_remote(self):
        for place in ("Remote - US", "Remote (United States)", "Remote US", "Remote - FL; Remote - GA; Remote - NC",
                      "Remote, Canada; Remote, United States", "San Francisco, CA or Remote (U.S.)",
                      "San Francisco, New York City, Seattle, Chicago, US-Remote"):
            self.check(MEETS, place)
        for place in ("Remote", "Distributed", "Remote - SF Bay Area", "Remote - CA; Remote - TX"):
            self.check(ASK, place)
        for place in ("Remote - TX", "Remote - Canada", "Remote, United Kingdom", "Remote - India"):
            self.check(SKIP, place)

    def test_workplace_field(self):
        self.check(MEETS, "United States", workplace="remote")
        self.check(MEETS, "Remote", workplace="remote", country="US")
        self.check(ASK, "San Francisco, CA", workplace="remote")
        self.check(ASK, "New York, NY", workplace="remote")
        self.check(MEETS, "Atlanta, Georgia", workplace="hybrid")
        self.check(MEETS, "New York, NY", "San Francisco", workplace="hybrid")
        self.check(SKIP, "New York, NY", workplace="hybrid")
        self.check(ASK, "Hayward, CA", workplace="onsite")
        self.check(SKIP, "Atlanta, GA", workplace="onsite")
        self.check(SKIP, "Los Angeles, CA", workplace="onsite")
        self.check(ASK, "Remote (US)", workplace="hybrid")

    def test_same_name_elsewhere(self):
        self.check(SKIP, "Decatur, IL", workplace="hybrid")
        self.check(MEETS, "Decatur, GA", workplace="hybrid")
        self.check(SKIP, "Tbilisi, Georgia", workplace="remote")
        self.check(SKIP, "Indianapolis, Indiana", workplace="hybrid")
        self.check(SKIP, "Berlin, DE", workplace="remote")
        self.check(SKIP, "Toronto, ON, CA", workplace="remote")

    def test_description_fills_the_gap(self):
        self.check(MEETS, "Atlanta, Georgia", text="We work a hybrid schedule.")
        self.check(MEETS, "San Francisco, CA", text="We work in person three days a week in SF.")
        self.check(ASK, "San Francisco, CA", text="Work in office 5 days a week.")
        self.check(ASK, "San Francisco, CA")
        self.check(SKIP, "Seattle, Washington")
        self.check(SKIP, "Seattle, Washington", text="Acting as a hybrid coach, project manager and expert")

    def test_state_limits_in_description(self):
        self.check(ASK, "Remote - US", text="You must reside in Texas, Florida, Ohio or Utah.")
        self.check(MEETS, "Remote - US", text="We hire in Texas, Florida, Georgia and Ohio.")
        self.check(SKIP, "Remote - US", text="We are unable to hire in Georgia or Alaska.")
        self.check(MEETS, "Remote - US", text="Pay if based in Colorado, Hawaii, Illinois or Ohio: $90,000.")


if __name__ == "__main__":
    unittest.main()
