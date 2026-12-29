"""The command you run: python -m jobfinder"""

import argparse
import csv
import json
import re
import sys
import webbrowser
from datetime import date
from pathlib import Path

from .feeds import FEED_URLS, Company, read_all
from .models import Result, Verdict
from .report import write_csv, write_html
from .rules import decide, load_toml, rank, remove_duplicates, simplify, simplify_title
from .store import JobStore

ROOT = Path(__file__).resolve().parent.parent


def load_companies(path: Path) -> list[Company]:
    data = load_toml(path)
    unknown = set(data) - set(FEED_URLS)
    if unknown:
        raise ValueError(f"{path.name} has an unknown feed: {', '.join(sorted(unknown))}")
    return [Company(source, board, name) for source, boards in data.items() for board, name in boards.items()]


def load_applied(path: Path) -> set[tuple[str, str]]:
    """Read applied.csv, so jobs you already applied to are skipped."""
    if not path.exists():
        return set()
    with path.open(encoding="utf-8-sig", newline="") as file:
        return {(simplify(row.get("company") or ""), simplify_title(row.get("title") or ""))
                for row in csv.DictReader(file)}


def sample_fetch(url: str):
    """Stand in for the internet: read the matching file from samples/."""
    source = next(name for name, address in FEED_URLS.items() if url.startswith(address.split("{")[0]))
    board = re.search(r"(?:boards|postings|job-board)/([^/?]+)", url)[1]
    path = ROOT / "samples" / f"{source}_{board}.json"
    if not path.exists():
        raise TimeoutError("sample of a feed that doesn't respond")
    return json.loads(path.read_text(encoding="utf-8"))


def show_progress(company: Company, count: int, problem: str | None):
    print(f"  {company.name:<28} {problem or f'{count:,} jobs'}")


def run(sample: bool = False, today: str | None = None, open_page: bool = True) -> Path:
    today = today or date.today().isoformat()
    rules = load_toml(ROOT / "rules.toml")
    companies = load_companies(ROOT / "samples" / "companies.toml" if sample else ROOT / "companies.toml")
    output = ROOT / "output" / "sample" if sample else ROOT / "output"
    output.mkdir(parents=True, exist_ok=True)

    print(f"Reading {len(companies)} companies...")
    options = {"fetch": sample_fetch} if sample else {}
    jobs, problems = read_all(companies, progress=show_progress, **options)
    if not jobs:
        raise SystemExit("\nNo feed responded, so nothing was saved. Check your internet connection and try again.")

    applied = load_applied(ROOT / "applied.csv")
    results = [Result(job, decide(job, rules, applied)) for job in jobs]
    results = sorted(remove_duplicates(results), key=rank)

    store = JobStore(output / "seen-jobs.db" if sample else ROOT / "data" / "seen-jobs.db")
    try:
        shown = store.choose_new(results, today)
    finally:
        store.close()

    page = output / f"shortlist-{today}.html"
    write_html(page, today, shown, results, problems, len(jobs), sample)
    write_csv(output / f"all-decisions-{today}.csv", results)

    meets = sum(result.decision.verdict is Verdict.MEETS for result in shown)
    print(f"\nRead {len(jobs):,} postings. New today: {meets} meet your rules, {len(shown) - meets} to ask you about.")
    if problems:
        print(f"Feeds that didn't respond: {len(problems)}. They're listed at the bottom of the page.")
    print(f"Shortlist: {page}")
    if open_page:
        webbrowser.open(page.as_uri())
    return page


def main():
    if hasattr(sys.stdout, "reconfigure"):      # some Windows consoles can't print every character
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="jobfinder", description="Find jobs that match your rules.")
    parser.add_argument("--sample", action="store_true", help="use made-up jobs instead of the internet")
    parser.add_argument("--no-open", action="store_true", help="don't open the shortlist in your browser")
    options = parser.parse_args()
    run(sample=options.sample, open_page=not options.no_open)


if __name__ == "__main__":
    main()
