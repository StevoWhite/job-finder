"""Work out where a job can be done, and what the rules say about that.

A posting can list several places, such as "San Francisco, CA or Remote (US)".
Each place is judged on its own and the best answer wins, because an applicant only
needs one of them to work.
"""

import re
from dataclasses import dataclass

from .models import Job, Verdict

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts",
    "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
    "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "DC": "District of Columbia",
}

OTHER_US_CITIES = (
    "new york|nyc|brooklyn|seattle|bellevue|chicago|austin|dallas|houston|boston|cambridge, ma|denver|boulder|"
    "los angeles|san diego|irvine|santa monica|portland|phoenix|philadelphia|pittsburgh|miami|tampa|orlando|"
    "nashville|charlotte|raleigh|durham|detroit|minneapolis|salt lake city|lehi|las vegas|baltimore|st\\.? louis|"
    "kansas city|columbus|indianapolis|washington,? d\\.?c"
)
ABROAD = (
    "canada|toronto|vancouver|montr[eé]al|ottawa|calgary|waterloo|ontario|british columbia|quebec|alberta|mexico|"
    "brazil|brasil|s[aã]o paulo|argentina|buenos aires|colombia|bogot[aá]|chile|peru|uruguay|costa rica|latam|"
    "latin america|united kingdom|\\buk\\b|england|scotland|london|manchester|edinburgh|ireland|dublin|france|paris|"
    "germany|berlin|munich|hamburg|spain|madrid|barcelona|portugal|lisbon|italy|milan|netherlands|amsterdam|belgium|"
    "brussels|switzerland|zurich|zürich|geneva|austria|vienna|sweden|stockholm|norway|oslo|denmark|copenhagen|finland|"
    "helsinki|poland|warsaw|krakow|kraków|czech|prague|hungary|budapest|romania|bucharest|bulgaria|sofia|serbia|"
    "belgrade|greece|athens|turkey|türkiye|istanbul|ukraine|estonia|latvia|lithuania|croatia|slovakia|slovenia|cyprus|"
    "luxembourg|iceland|armenia|israel|tel aviv|\\buae\\b|emirates|dubai|abu dhabi|saudi|\\bksa\\b|riyadh|qatar|"
    "egypt|nigeria|lagos|kenya|nairobi|south africa|india|bangalore|bengaluru|hyderabad|mumbai|pune|delhi|gurgaon|"
    "gurugram|noida|chennai|pakistan|bangladesh|sri lanka|singapore|malaysia|indonesia|jakarta|philippines|manila|"
    "thailand|bangkok|vietnam|china|shanghai|beijing|shenzhen|hong kong|taiwan|taipei|japan|tokyo|korea|seoul|"
    "australia|sydney|melbourne|brisbane|new zealand|auckland|europe|\\bemea\\b|\\bapac\\b|\\beu\\b"
)

_ABROAD = re.compile(rf"\b(?:{ABROAD})\b", re.I)
# These state codes are also country codes ("Berlin, DE"), so they don't prove a place is in the US.
_AMBIGUOUS_CODES = {"CA", "IN", "DE", "CO", "IL", "AR", "MT"}
_OTHER_CITY = re.compile(rf"\b(?:{OTHER_US_CITIES})\b", re.I)
_WHOLE_US = re.compile(r"united states|\bU\.?S\.?(?:A\b|\b|$|(?=\W))|north america|\bamericas\b|nationwide|continental us", re.I)
_ANYWHERE = re.compile(r"anywhere|worldwide|global|any location", re.I)
_REMOTE = re.compile(r"\bremote|distributed|work from home|\bwfh\b|anywhere|home ?based", re.I)
_HYBRID = re.compile(r"hybrid", re.I)
_ONSITE = re.compile(r"on-?site|in[- ]office|in[- ]person", re.I)
_FILLER = re.compile(r"remote|distributed|hybrid|flexible|on-?site|in[- ]office|in[- ]person|first|office|only|friendly|[\W_]", re.I)
_STATE_CODE = re.compile(rf"\b(?:{'|'.join(STATES)})\b")
_STATE_NAME = re.compile(rf"\b(?:{'|'.join(sorted(STATES.values(), key=len, reverse=True))})\b", re.I)
_CODE_FOR = {name.lower(): code for code, name in STATES.items()}

# Clues in a description, used only when the feed has no workplace field.
_TEXT_HYBRID = re.compile(
    r"\bhybrid (?:\w+ )?(?:role|position|work|schedule|model|policy|environment|arrangement|opportunity|basis)|"
    r"(?:\d|two|three|four)(?: or more)? days (?:a|per|each) week|(?:\d|two|three|four) days in[- ](?:the )?office|"
    r"in-office (?:anchor )?days", re.I)
_TEXT_ONSITE = re.compile(
    r"(?:fully|100%) (?:on-?site|in[- ](?:office|person))|(?:5|five) days (?:a|per) week|"
    r"this (?:role|position|job) is (?:based )?(?:on-?site|in[- ](?:office|person))", re.I)
_TEXT_REMOTE = re.compile(
    r"(?:fully|100%|completely) remote|(?:role|position|job|opportunity) (?:is|can be) (?:\w+ )?remote|"
    r"\bremote (?:role|position|opportunity|job)\b", re.I)


@dataclass(frozen=True)
class PlaceDecision:
    verdict: Verdict
    reason: str
    remote: bool = False
    portable: bool = False      # you could keep the job after moving to San Francisco


def states_in(text: str) -> set[str]:
    found = set(_STATE_CODE.findall(text))
    return found | {_CODE_FOR[name.lower()] for name in _STATE_NAME.findall(text)}


def split_places(location: str) -> list[str]:
    """Split "Austin, TX; Remote - US" into single places, keeping "Austin, TX" whole."""
    places = []
    for chunk in re.split(r"\s*[;•|\n]\s*|\s+or\s+|\s+/\s+", location):
        group = []
        for piece in (piece.strip() for piece in chunk.split(",")):
            bare = _FILLER.sub("", piece)
            belongs_to_previous = group and (
                not bare                                            # "United States, Remote"
                or piece.upper() in STATES or piece.lower() in _CODE_FOR    # "Austin, TX"
                or _WHOLE_US.fullmatch(piece)                       # "Austin, TX, United States"
                or _ABROAD.fullmatch(piece)                         # "Remote, Canada"
                or re.fullmatch(r"D\.?C\.?|ON|BC|QC|AB|MB|SK|NS", piece)    # DC and Canadian provinces
            )
            if belongs_to_previous:
                group[-1] += f", {piece}"
            elif piece:
                group.append(piece)
        places += group
    return places or [""]


def region_of(place: str, country: str, rules: dict) -> str:
    """Name the area a place belongs to, from most specific to least."""
    states = states_in(place)

    def lists_city(cities: list[str], state: str) -> bool:
        # "Decatur, IL" is not the Decatur near Atlanta, so a named state must agree.
        words = "|".join(re.escape(city) for city in cities)
        return bool(re.search(rf"\b(?:{words})\b", place, re.I)) and (not states or state in states)

    if re.search(r"tbilisi|batumi", place, re.I):       # Georgia the country
        return "abroad"
    if _ABROAD.search(place) and not _WHOLE_US.search(place) and not states - _AMBIGUOUS_CODES:
        return "abroad"
    if lists_city(rules["places"]["atlanta"], "GA"):
        return "atlanta"
    if lists_city(rules["places"]["bay_area"], "CA"):
        return "bay area"
    if "GA" in states:
        return "georgia"
    if "CA" in states and len(states) == 1:
        return "california"
    if states or _OTHER_CITY.search(place):
        return "other state"
    if _WHOLE_US.search(place):
        return "us"
    if _ANYWHERE.search(place):
        return "anywhere"
    in_us = country.strip().lower() in ("us", "usa", "united states", "united states of america")
    if country and not in_us:
        return "abroad"
    if not _FILLER.sub("", place):
        return "us" if in_us else "blank"
    return "unknown"


def workplace_from_text(text: str) -> str | None:
    # Hybrid is checked before remote because hybrid posts often mention both.
    if _TEXT_ONSITE.search(text):
        return "onsite"
    if _TEXT_HYBRID.search(text):
        return "hybrid"
    if _TEXT_REMOTE.search(text):
        return "remote"
    return None


def _judge_remote(place: str, region: str, stated_in_place: bool) -> PlaceDecision:
    if region in ("us", "anywhere"):
        return PlaceDecision(Verdict.MEETS, "Remote across the US", True, True)
    if region in ("atlanta", "georgia"):
        return PlaceDecision(Verdict.MEETS, "Remote and open to Georgia", True)
    if region in ("bay area", "california"):
        return PlaceDecision(Verdict.ASK, f"Remote, but listed under {place}, so it may be limited to California", True, True)
    if region == "other state":
        if stated_in_place:
            return PlaceDecision(Verdict.SKIP, f"Remote only in other states ({place})", True)
        return PlaceDecision(Verdict.ASK, f"Remote, but listed under {place}. Check that Georgia is allowed", True)
    if region == "abroad":
        return PlaceDecision(Verdict.SKIP, f"Outside the US ({place or 'remote'})", True)
    return PlaceDecision(Verdict.ASK, "Remote, but doesn't say which states or countries are allowed", True)


def judge_place(place: str, job: Job, text_workplace: str | None, rules: dict) -> PlaceDecision:
    region = region_of(place, job.country, rules)
    if region == "abroad":
        return PlaceDecision(Verdict.SKIP, f"Outside the US ({place or job.country})")

    in_place = ("remote" if _REMOTE.search(place) else "hybrid" if _HYBRID.search(place)
                else "onsite" if _ONSITE.search(place) else None)
    if in_place == "remote" and _HYBRID.search(place):
        in_place = "hybrid"
    if in_place == "remote" and job.workplace in ("hybrid", "onsite"):
        return PlaceDecision(Verdict.ASK, f"Listed as both {job.workplace} and remote")
    workplace = job.workplace or in_place or text_workplace
    where = place or "an unnamed place"
    vague = region in ("us", "georgia", "anywhere", "blank")

    if workplace == "remote":
        return _judge_remote(place, region, stated_in_place=in_place == "remote")
    if workplace == "hybrid":
        if region in ("atlanta", "bay area"):
            return PlaceDecision(Verdict.MEETS, f"Hybrid: {place}")
        if vague:
            return PlaceDecision(Verdict.ASK, "Hybrid, but doesn't say which city")
        return PlaceDecision(Verdict.SKIP, f"Hybrid outside Atlanta and the Bay Area ({where})")
    if workplace == "onsite":
        if region == "bay area":
            return PlaceDecision(Verdict.ASK, f"Fully on-site in the Bay Area ({place})")
        if vague and region != "georgia":
            return PlaceDecision(Verdict.ASK, "On-site, but doesn't say which city")
        return PlaceDecision(Verdict.SKIP, f"Fully on-site outside the Bay Area ({where})")
    if region in ("atlanta", "bay area") or vague:
        return PlaceDecision(Verdict.ASK, f"Doesn't say if it's remote, hybrid or on-site ({where})")
    return PlaceDecision(Verdict.SKIP, f"In {where}, with no sign that it's remote")


def _state_limits(text: str) -> Verdict | None:
    """Look for "you must live in one of these states" in a remote posting."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
        # States listed beside pay are pay transparency notices, not limits.
        if "$" in sentence or re.search(r"salary|\bpay\b|compensation|range|privacy", sentence, re.I):
            continue
        if not re.search(r"resid|located|live in|hire|eligible|work from|based in", sentence, re.I):
            continue
        states = states_in(sentence)
        excludes = re.search(r"\bnot\b|unable|cannot|can't|except|exclud", sentence, re.I)
        if excludes and "GA" in states:
            return Verdict.SKIP
        if not excludes and "GA" not in states and (
                len(states) >= 3 or re.search(r"must (?:reside|live|be located|be based) in", sentence, re.I) and states):
            return Verdict.ASK
    return None


def judge_location(job: Job, rules: dict) -> PlaceDecision:
    text_workplace = workplace_from_text(job.text)
    places = [place for location in job.locations for place in split_places(location)]
    best = min((judge_place(place, job, text_workplace, rules) for place in places),
               key=lambda decision: (decision.verdict, not decision.portable))
    if best.remote and best.verdict is Verdict.MEETS:
        limits = _state_limits(job.text)
        if limits is Verdict.SKIP:
            return PlaceDecision(Verdict.SKIP, "Remote, but the description rules out Georgia", True)
        if limits is Verdict.ASK:
            return PlaceDecision(Verdict.ASK, "Remote, but the description limits it to certain states", True)
    return best
