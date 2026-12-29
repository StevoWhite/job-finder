"""Whole-program tests: feeds, memory, the report, and a full run on the sample data."""

import csv
import io
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from jobfinder import __main__ as app
from jobfinder.feeds import Company, read_all, read_company
from jobfinder.models import Decision, Job, Result, Verdict
from jobfinder.report import write_csv, write_html
from jobfinder.store import JobStore


def result(verdict, job_id="1", **changes):
    details = {"title": "Software Engineer", "url": "https://example.com/1"} | changes
    return Result(Job("lever", "x", job_id, "Example", locations=["Atlanta, GA"], text="", **details),
                  Decision(verdict, ["A reason"], track=1))


class FeedTests(unittest.TestCase):
    def read(self, source, board):
        jobs, problem = read_company(Company(source, board, board.title()), app.sample_fetch)
        self.assertIsNone(problem)
        return {job.job_id: job for job in jobs}

    def test_greenhouse(self):
        jobs = self.read("greenhouse", "peachtree")
        self.assertIn("Bachelor\u2019s degree or equivalent", jobs["1"].text)
        self.assertNotIn("<", jobs["1"].text)
        self.assertEqual(jobs["1"].pay.low, 95_000)
        self.assertEqual(jobs["8"].locations, ["Hybrid - San Francisco", "Hybrid - London"])

    def test_lever(self):
        job = self.read("lever", "baybridge")["a1"]
        self.assertEqual((job.workplace, job.pay.low, job.pay.high), ("hybrid", 140_000, 180_000))

    def test_ashby_workplace_beats_is_remote(self):
        self.assertEqual(self.read("ashby", "northstar")["n3"].workplace, "hybrid")

    def test_bad_feeds_never_stop_the_run(self):
        def fetch(url):
            if "missing" in url:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            if "broken" in url:
                return {"unexpected": "format"}
            return app.sample_fetch(url)
        companies = [Company("lever", name, name) for name in ("missing", "baybridge", "closedco")]
        companies.append(Company("ashby", "broken", "broken"))
        jobs, problems = read_all(companies, fetch)
        self.assertEqual(len(jobs), 5)
        self.assertEqual(len(problems), 3)
        self.assertEqual(problems["missing (lever)"], "no such board")


class StoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = JobStore(Path(folder.name) / "jobs.db")
        self.addCleanup(self.store.close)       # runs first, so Windows can delete the file

    def count(self, verdict, day):
        return len(self.store.choose_new([result(verdict)], day))

    def test_a_job_is_shown_on_one_day_only(self):
        self.assertEqual(self.count(Verdict.ASK, "2026-01-01"), 1)
        self.assertEqual(self.count(Verdict.ASK, "2026-01-01"), 1)      # second run, same day
        self.assertEqual(self.count(Verdict.ASK, "2026-01-02"), 0)

    def test_it_returns_when_the_verdict_improves(self):
        self.assertEqual(self.count(Verdict.SKIP, "2026-01-01"), 0)
        self.assertEqual(self.count(Verdict.ASK, "2026-01-02"), 1)
        self.assertEqual(self.count(Verdict.MEETS, "2026-01-03"), 1)
        self.assertEqual(self.count(Verdict.ASK, "2026-01-04"), 0)


class ReportTests(unittest.TestCase):
    def test_text_from_the_internet_is_made_safe(self):
        nasty = result(Verdict.MEETS, title="=cmd <script>alert(1)</script>", url="javascript:alert(1)")
        with tempfile.TemporaryDirectory() as folder:
            page, sheet = Path(folder) / "a.html", Path(folder) / "a.csv"
            write_html(page, "2026-01-01", [nasty], [nasty], {}, 1)
            write_csv(sheet, [nasty])
            text = page.read_text(encoding="utf-8")
            self.assertNotIn("<script>alert", text)
            self.assertNotIn('href="javascript', text)
            with sheet.open(encoding="utf-8-sig", newline="") as file:
                self.assertTrue(list(csv.DictReader(file))[0]["Title"].startswith("'="))


class FullRunTests(unittest.TestCase):
    def test_sample_run(self):
        expected = {
            ("Peachtree Labs", "Software Engineer"): "Meets my rules",
            ("Peachtree Labs", "Software Engineer, Platform"): "Meets my rules",
            ("Peachtree Labs", "Senior Data Engineer"): "Skip",
            ("Peachtree Labs", "Help Desk Technician"): "Ask me",
            ("Peachtree Labs", "Data Engineer"): "Ask me",
            ("Peachtree Labs", "Support Engineer (Contract)"): "Skip",
            ("Baybridge Robotics", "AI Engineer"): "Meets my rules",
            ("Baybridge Robotics", "Systems Administrator"): "Ask me",
            ("Baybridge Robotics", "IT Support Engineer"): "Ask me",
            ("Baybridge Robotics", "Solutions Engineer"): "Skip",
            ("Baybridge Robotics", "Automation Engineer Intern"): "Skip",
            ("Northstar AI", "Forward Deployed Engineer"): "Meets my rules",
            ("Northstar AI", "Technical Support Engineer"): "Meets my rules",
            ("Northstar AI", "Machine Learning Engineer"): "Skip",
            ("Northstar AI", "Software Engineer"): "Ask me",
            ("Northstar AI", "Data Engineer"): "Skip",
        }
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("samples", "rules.toml"):
                source, target = app.ROOT / name, root / name
                if source.is_dir():
                    target.mkdir()
                    for file in source.iterdir():
                        (target / file.name).write_bytes(file.read_bytes())
                else:
                    target.write_bytes(source.read_bytes())
            with patch.object(app, "ROOT", root), redirect_stdout(io.StringIO()):
                page = app.run(sample=True, today="2026-01-01", open_page=False)
            with (page.parent / "all-decisions-2026-01-01.csv").open(encoding="utf-8-sig", newline="") as file:
                found = {(row["Company"], row["Title"]): row["Verdict"] for row in csv.DictReader(file)}
            self.assertIn("Closed Company (lever)", page.read_text(encoding="utf-8"))
        self.assertEqual(found, expected)


if __name__ == "__main__":
    unittest.main()
