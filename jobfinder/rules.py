"""Apply the written rules to one job.

Each check returns a (verdict, reason) pair. The strictest verdict decides, and
every reason at that level is kept, so the shortlist always explains itself.
"""

import re
import tomllib
from pathlib import Path

from . import extract
from .models import Decision, Job, Result, Verdict
from .places import PlaceDecision, judge_location

MEETS, ASK, SKIP = Verdict.MEETS, Verdict.ASK, Verdict.SKIP
Check = tuple[Verdict, str]


def load_toml(path: Path) -> dict:
    # utf-8-sig copes with the invisible mark some Windows editors add.
    return tomllib.loads(path.read_text(encoding="utf-8-sig"))


# ---------- What kind of job is it? ----------

def _has_phrase(title: str, phrase: str) -> bool:
    """Whole words only. "engineer + ai" means both parts appear, in any order."""
    return all(re.search(rf"(?<!\w){re.escape(part.strip())}(?!\w)", title, re.I) for part in phrase.split("+"))


def _has_any(title: str, phrases: list[str]) -> bool:
    return any(_has_phrase(title, phrase) for phrase in phrases)


def find_track(job: Job, rules: dict) -> int:
    """1 top priority, 2 strong bridge, 3 pay raise track, 0 not a target role."""
    titles = rules["titles"]
    main_part = re.split(r"\s[-\u2013\u2014|]\s|,|\(", job.title)[0]
    if _has_any(main_part, titles["management"]) or _has_any(job.title, titles["never"]):
        return 0
    if _has_any(job.title, titles["top_priority"]):
        return 1
    if _has_any(job.title, titles["strong_bridges"]):
        # A bridge only counts when the job involves writing code.
        return 2 if _has_any(job.text, titles["code_words"]) else 3
    if _has_any(job.title, titles["pay_raise"]):
        return 3
    return 0


# ---------- One function per rule ----------

def check_employment(job: Job) -> Check:
    kind = job.employment_type.lower()
    title = re.sub(r"smart contracts?", "", job.title.lower())
    if re.search(r"contract|temp|intern|fixed|student|co-op|freelance", kind):
        return SKIP, f"Not a permanent job ({job.employment_type})"
    if "part" in kind and "full" not in kind:
        return SKIP, "Part-time"
    if match := re.search(r"\b(?:intern|internship|co-op|contract|contractor|temporary|temp|part[- ]time|fixed[- ]term|freelance)\b", title):
        return SKIP, f"Not a permanent full-time job (title says \"{match[0]}\")"
    if extract.says_contract(job.text):
        return SKIP, "The description says it's contract, temporary or part-time"
    if kind:
        return MEETS, "Full-time"
    return MEETS, "No sign of contract or part-time work"


def check_experience(job: Job, rules: dict) -> Check:
    limits = rules["experience"]
    if _has_any(job.title, limits["too_senior"]) and not _has_phrase(job.title, "technical staff"):
        return SKIP, "Title is staff level or above"
    years = extract.find_years(job.text)
    if years is None:
        if _has_any(job.title, limits["senior"]):
            return ASK, "Senior title, and no years of experience stated"
        return MEETS, "No years of experience stated"
    if years <= limits["max_years"]:
        return MEETS, f"Asks for {years} year{'' if years == 1 else 's'} of experience"
    if years <= limits["ask_up_to_years"]:
        return ASK, f"Asks for {years} years of experience"
    return SKIP, f"Asks for {years} years of experience"


def check_degree(job: Job) -> Check:
    if extract.degree_required(job.text):
        return ASK, "Seems to require a degree"
    return MEETS, "No strict degree requirement found"


def check_company(job: Job, rules: dict) -> Check:
    if _has_any(job.company, rules["companies"]["ask_first"]):
        return ASK, f"{job.company} is on your ask-first list"
    return MEETS, ""


def check_warnings(job: Job) -> Check:
    if extract.pays_crypto(job.text):
        return SKIP, "Pays in cryptocurrency"
    if extract.asks_for_money(job.text):
        return SKIP, "Asks applicants for money"
    if extract.mentions_ssn(job.text):
        return ASK, "Mentions a Social Security number or bank details. Check when they ask for it"
    return MEETS, ""


def check_pay(job: Job, track: int, place: PlaceDecision, rules: dict) -> tuple[Check, bool]:
    """Returns the check, and whether the job counts as a remote stepping stone."""
    limits, pay = rules["pay"], job.pay
    if pay is None:
        return (ASK, "No pay posted"), False
    if pay.low is None:
        if pay.high < limits["minimum"]:
            return (SKIP, f"Pay is too low ({pay})"), False
        return (ASK, f"Only the top of the pay range is posted ({pay})"), False
    if pay.commission:
        return (ASK, f"Pay includes commission ({pay})"), False
    if pay.low >= limits["minimum"]:
        return (MEETS, f"Pays {pay}"), False

    # Below the normal minimum. A portable remote job may still be worth it.
    if (place.remote and place.portable and pay.low >= limits["stepping_stone_ask"]
            and not extract.has_odd_hours(job.text)):
        step_up = track in (1, 2) or _has_any(job.title, rules["titles"]["step_up"])
        if pay.low < limits["stepping_stone"]:
            return (ASK, f"Possible stepping stone, but pay starts at ${pay.low:,}"), True
        if not step_up:
            return (ASK, f"Possible stepping stone at {pay}. Is it a step up from your current job?"), True
        return (MEETS, f"Remote stepping stone, pays {pay}"), True

    if pay.high > limits["minimum"]:
        return (ASK, f"Pay range starts below ${limits['minimum']:,} ({pay})"), False
    return (SKIP, f"Pay is too low ({pay})"), False


# ---------- Put it together ----------

def decide(job: Job, rules: dict, applied: set[tuple[str, str]] = frozenset()) -> Decision:
    track = find_track(job, rules)
    if track == 0:
        return Decision(SKIP, ["Not one of your target roles"])
    if (simplify(job.company), simplify_title(job.title)) in applied:
        return Decision(SKIP, ["Already applied"], track)

    place = judge_location(job, rules)
    pay_check, stepping_stone = check_pay(job, track, place, rules)
    checks = [
        (place.verdict, place.reason),
        pay_check,
        check_experience(job, rules),
        check_degree(job),
        check_employment(job),
        check_company(job, rules),
        check_warnings(job),
    ]
    verdict = max(verdict for verdict, _ in checks)
    reasons = [reason for level, reason in checks if level == verdict and reason]
    return Decision(verdict, reasons, track, stepping_stone and verdict is not SKIP)


# ---------- Duplicates and ranking ----------

def simplify(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.lower()))


def simplify_title(title: str) -> str:
    """Ignore place words, so "Engineer (Remote)" and "Engineer - US" match."""
    title = re.sub(r"\b(?:remote|hybrid|on-?site|united states|usa|us)\b", " ", title.lower())
    return simplify(title)


def rank(result: Result) -> tuple:
    """Sort key: best verdict, then track, then fewest open questions, then pay.

    The pay raise track is ranked by pay alone, as the rules ask.
    """
    decision, pay = result.decision, result.job.pay
    questions = len(decision.reasons) if decision.verdict is ASK and decision.track != 3 else 0
    starting_pay = (pay.low or 0) if pay else 0
    return decision.verdict, decision.track or 9, questions, -starting_pay, result.job.company.lower(), result.job.title


def remove_duplicates(results: list[Result]) -> list[Result]:
    """Keep the best posting of each job.

    Companies often post one job once per city. Judging every copy before
    merging matters: the Atlanta copy may pass while the New York copy fails.
    """
    best: dict[tuple[str, str], Result] = {}
    for result in sorted(results, key=rank):
        name = (simplify(result.job.company), simplify_title(result.job.title))
        if name in best:
            best[name].duplicates.append(result.job)
        else:
            best[name] = result
    return list(best.values())
