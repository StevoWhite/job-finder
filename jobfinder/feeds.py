"""Download the three public feeds and turn each posting into a Job.

Each feed names its fields differently. The parse_* functions hide those
differences, so the rest of the program only ever deals with Job objects.
"""

import gzip
import html
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser

from .extract import find_pay, yearly
from .models import Job, Pay

FEED_URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true",
}
TIMEOUT_SECONDS = 30
WORKERS = 6     # a few downloads at once is quick without hammering the feeds


@dataclass(frozen=True)
class Company:
    source: str
    board: str
    name: str


# ---------- HTML to text ----------

class _TextExtractor(HTMLParser):
    """Collects visible text, starting a new line at each block element."""

    BLOCKS = {"p", "div", "li", "ul", "ol", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
    HIDDEN = {"script", "style"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden_depth += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.HIDDEN:
            self.hidden_depth = max(0, self.hidden_depth - 1)
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden_depth:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)


# ---------- One parser per feed ----------

def _workplace(value) -> str | None:
    cleaned = str(value or "").lower().replace("-", "").replace(" ", "")
    return cleaned if cleaned in ("remote", "hybrid", "onsite") else None


def parse_greenhouse(data: dict, company: Company) -> list[Job]:
    jobs = []
    for item in data["jobs"]:
        # The description is HTML that was encoded a second time, so it is
        # decoded once here and html_to_text() handles what remains.
        text = html_to_text(html.unescape(item.get("content") or ""))
        location = (item.get("location") or {}).get("name") or ""
        locations = [location]
        # Some companies put only "Hybrid" as the location and keep the
        # cities in a separate list of offices.
        if location.strip().lower() in ("", "hybrid", "in-office", "in office", "on-site"):
            offices = [office.get("name") or "" for office in item.get("offices") or []]
            locations = [f"{location} - {name}" for name in offices if name] or [location]
        employment = ""
        for extra in item.get("metadata") or []:
            if (extra.get("name") or "").lower() in ("employment type", "employee type"):
                employment = str(extra.get("value") or "")
        jobs.append(Job(
            source="greenhouse", board=company.board, job_id=str(item["id"]),
            company=company.name, title=item["title"].strip(), url=item["absolute_url"],
            locations=locations, text=text, employment_type=employment,
            pay=find_pay(text), posted=(item.get("first_published") or "")[:10],
        ))
    return jobs


def parse_lever(data: list, company: Company) -> list[Job]:
    jobs = []
    for item in data:
        categories = item.get("categories") or {}
        sections = [item.get("descriptionPlain") or ""]
        for section in item.get("lists") or []:
            sections += [section.get("text") or "", html_to_text(section.get("content") or "")]
        sections += [item.get("additionalPlain") or "", item.get("salaryDescriptionPlain") or ""]
        text = "\n".join(sections)
        created = item.get("createdAt")
        posted = datetime.fromtimestamp(created / 1000, timezone.utc).date().isoformat() if created else ""
        jobs.append(Job(
            source="lever", board=company.board, job_id=item["id"],
            company=company.name, title=item["text"].strip(), url=item["hostedUrl"],
            locations=categories.get("allLocations") or [categories.get("location") or ""],
            text=text, workplace=_workplace(item.get("workplaceType")),
            employment_type=categories.get("commitment") or "",
            country=item.get("country") or "",
            pay=_lever_pay(item.get("salaryRange")) or find_pay(text), posted=posted,
        ))
    return jobs


def _lever_pay(salary: dict | None) -> Pay | None:
    if not salary or salary.get("currency") != "USD" or not salary.get("max"):
        return None
    interval = salary.get("interval") or ""
    low = yearly(salary["min"], interval) if salary.get("min") else None
    return Pay(low, yearly(salary["max"], interval))


def parse_ashby(data: dict, company: Company) -> list[Job]:
    jobs = []
    for item in data["jobs"]:
        if item.get("isListed") is False:
            continue
        # isRemote is true on many hybrid jobs, so workplaceType decides and
        # isRemote is only a fallback for when that field is empty.
        workplace = _workplace(item.get("workplaceType"))
        if workplace is None and item.get("isRemote"):
            workplace = "remote"
        locations = [item.get("location") or ""]
        locations += [place.get("location") or "" for place in item.get("secondaryLocations") or []]
        address = (item.get("address") or {}).get("postalAddress") or {}
        text = item.get("descriptionPlain") or html_to_text(item.get("descriptionHtml") or "")
        jobs.append(Job(
            source="ashby", board=company.board, job_id=item["id"],
            company=company.name, title=item["title"].strip(), url=item["jobUrl"],
            locations=locations, text=text, workplace=workplace,
            employment_type=item.get("employmentType") or "",
            country=address.get("addressCountry") or "",
            pay=_ashby_pay(item.get("compensation")) or find_pay(text),
            posted=(item.get("publishedAt") or "")[:10],
        ))
    return jobs


def _ashby_pay(compensation: dict | None) -> Pay | None:
    """Combine every US dollar salary range. Equity and bonuses are ignored."""
    lows, highs = [], []
    for tier in (compensation or {}).get("compensationTiers") or []:
        for part in tier.get("components") or []:
            if part.get("compensationType") != "Salary" or part.get("currencyCode") != "USD":
                continue
            low, high = part.get("minValue"), part.get("maxValue")
            if low or high:
                interval = part.get("interval") or ""
                lows.append(yearly(low, interval) if low else None)
                highs.append(yearly(high or low, interval))
    if not highs:
        return None
    return Pay(None if None in lows else min(lows), max(highs))


PARSERS = {"greenhouse": parse_greenhouse, "lever": parse_lever, "ashby": parse_ashby}


# ---------- Downloading ----------

def download(url: str):
    """Fetch a URL and decode its JSON, trying once more after a brief failure."""
    request = urllib.request.Request(url, headers={
        "User-Agent": "JobFinder/1.0 (personal job search)",
        "Accept-Encoding": "gzip",
    })
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            return json.loads(body)
        except urllib.error.HTTPError as error:
            # 404 means there is no such board, so asking again is pointless.
            if attempt == 2 or error.code < 500 and error.code != 429:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
        time.sleep(2)


def read_company(company: Company, fetch=download) -> tuple[list[Job], str | None]:
    """Return (jobs, problem). One bad feed must never stop the whole run."""
    url = FEED_URLS[company.source].format(board=urllib.parse.quote(company.board, safe=""))
    try:
        return PARSERS[company.source](fetch(url), company), None
    except urllib.error.HTTPError as error:
        return [], "no such board" if error.code == 404 else f"the feed answered with error {error.code}"
    except Exception as error:      # timeouts, bad JSON, a changed feed format
        return [], f"{type(error).__name__}: {error}"


def read_all(companies: list[Company], fetch=download, progress=lambda *_: None):
    """Read every company. Returns (all jobs, {company name: problem})."""
    jobs, problems = [], {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = pool.map(lambda company: read_company(company, fetch), companies)
        for company, (found, problem) in zip(companies, results):
            jobs += found
            if problem:
                problems[f"{company.name} ({company.source})"] = problem
            progress(company, len(found), problem)
    return jobs, problems
