"""Write the shortlist as a web page, and every decision as a spreadsheet file."""

import csv
import html
from collections import Counter
from pathlib import Path

from .models import Result, Verdict

TRACKS = {1: "Top priority", 2: "Strong bridge", 3: "Pay raise track"}

STYLE = """
:root { color-scheme: light dark; --line: #8884; --soft: #8881; --muted: #777; --link: #1a5fb4 }
@media (prefers-color-scheme: dark) { :root { --muted: #aaa; --link: #8ab8ff } }
body { font: 16px/1.5 "Segoe UI", system-ui, sans-serif; max-width: 860px; margin: 0 auto; padding: 32px 20px 80px }
h1 { font-size: 28px; margin: 0 } h2 { font-size: 21px; margin: 40px 0 4px } h3 { font-size: 15px; margin: 24px 0 4px; color: var(--muted) }
a { color: var(--link) } a:visited { color: var(--muted) }
p.note, .meta, .why { color: var(--muted); margin: 2px 0 } .meta, .why, details { font-size: 14px }
input { font: inherit; width: 100%; box-sizing: border-box; padding: 9px 12px; margin-top: 20px; border: 1px solid var(--line); border-radius: 6px; background: transparent; color: inherit }
article { padding: 12px 0; border-top: 1px solid var(--line) } article > a { font-weight: 600; font-size: 17px }
.why { margin: 4px 0 0; padding-left: 18px } .stone { background: var(--soft); border: 1px solid var(--line); border-radius: 4px; padding: 0 6px; font-size: 13px }
"""

FILTER_SCRIPT = """
document.querySelector('input').addEventListener('input', event => {
  const wanted = event.target.value.toLowerCase();
  document.querySelectorAll('article').forEach(job => { job.hidden = !job.textContent.toLowerCase().includes(wanted) });
});
"""


def _link(url: str, label: str) -> str:
    # Only web addresses become links, since the text came from the internet.
    if not url.startswith(("https://", "http://")):
        return html.escape(label)
    return f'<a href="{html.escape(url)}" target="_blank" rel="noopener noreferrer">{html.escape(label)}</a>'


def _job_html(result: Result) -> str:
    job, decision = result.job, result.decision
    places = "; ".join(dict.fromkeys(place for place in job.locations if place)) or "Location not given"
    details = [job.company, places, job.workplace or "", str(job.pay) if job.pay else "No pay posted",
               f"posted {job.posted}" if job.posted else ""]
    stone = ' <span class="stone">Stepping stone</span>' if decision.stepping_stone else ""
    why = "".join(f"<li>{html.escape(reason)}</li>" for reason in decision.reasons)
    copies = ""
    if result.duplicates:
        links = ", ".join(_link(copy.url, "; ".join(filter(None, copy.locations)) or "copy") for copy in result.duplicates)
        copies = f"<details><summary>{len(result.duplicates)} more posting{'s' if len(result.duplicates) > 1 else ''} with this title</summary>{links}</details>"
    return (f"<article>{_link(job.url, job.title)}{stone}"
            f'<p class="meta">{html.escape(" · ".join(filter(None, details)))}</p>'
            f'<ul class="why">{why}</ul>{copies}</article>')


def _section(title: str, note: str, results: list[Result]) -> str:
    parts = [f"<h2>{title} ({len(results)})</h2><p class='note'>{note}</p>"]
    for track, name in TRACKS.items():
        group = [result for result in results if result.decision.track == track]
        if group:
            parts.append(f"<h3>{name} ({len(group)})</h3>" + "".join(map(_job_html, group)))
    return "".join(parts)


def write_html(path: Path, today: str, shown: list[Result], everything: list[Result],
               problems: dict[str, str], jobs_read: int, sample: bool = False):
    meets = [result for result in shown if result.decision.verdict is Verdict.MEETS]
    asks = [result for result in shown if result.decision.verdict is Verdict.ASK]
    skipped = [result for result in everything if result.decision.verdict is Verdict.SKIP]
    causes = Counter(_group_reason(result.decision.reasons[0]) for result in skipped)
    failed = "".join(f"<li>{html.escape(name)}: {html.escape(problem)}</li>" for name, problem in problems.items())
    failed = f"<h2>Feeds that didn't respond ({len(problems)})</h2><ul>{failed}</ul>" if problems else ""
    skip_rows = "".join(f"<li>{html.escape(cause)}: {count:,}</li>" for cause, count in causes.most_common())
    warning = "<p><strong>This is made-up sample data.</strong></p>" if sample else ""
    path.write_text(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Job shortlist, {today}</title><style>{STYLE}</style></head><body>
<h1>Job shortlist, {today}</h1>
<p class="note">Read {jobs_read:,} postings. {len(shown)} new since the last run.</p>{warning}
<input type="search" placeholder="Filter by title, company or place" aria-label="Filter jobs">
{_section("Meets my rules", "Every rule the finder can check passed.", meets)}
{_section("Ask me", "Nothing ruled these out, but each has something to look at first.", asks)}
<h2>Skipped ({len(skipped):,})</h2>
<p class="note">Counted by the first reason. The CSV file beside this page lists each job in your target roles.</p>
<ul>{skip_rows}</ul>{failed}<script>{FILTER_SCRIPT}</script></body></html>""", encoding="utf-8")


def _group_reason(reason: str) -> str:
    """Drop the details, so similar reasons are counted together."""
    if reason.startswith("Asks for") and "experience" in reason:
        return "Asks for too much experience"
    if reason.startswith("In ") and "no sign" in reason:
        return "Elsewhere in the US, not remote"
    return reason.split(" (")[0]


def _cell(value) -> str:
    """Stop Excel from running text that begins like a formula."""
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def write_csv(path: Path, results: list[Result]):
    # utf-8-sig makes Excel show accented letters correctly.
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(["Verdict", "Track", "Stepping stone", "Company", "Title", "Location", "Workplace", "Pay",
                         "Posted", "Reasons", "Link"])
        for result in results:
            job, decision = result.job, result.decision
            if not decision.track:      # thousands of unrelated roles would bury the useful rows
                continue
            writer.writerow(map(_cell, [
                decision.verdict.label, TRACKS[decision.track], "Yes" if decision.stepping_stone else "",
                job.company, job.title, "; ".join(filter(None, job.locations)), job.workplace or "", job.pay or "",
                job.posted, "; ".join(decision.reasons), job.url]))
