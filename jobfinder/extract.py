"""Find facts in the free text of a job description: pay, experience, degree, hours.

Pattern matching will sometimes miss. The aim is to miss safely: when a fact
can't be found, the rules send the job to "Ask me" instead of guessing.
"""

import re

from .models import Pay

HOURS_PER_YEAR = 2080       # 40 hours x 52 weeks
DASH = "[-\u2010-\u2015]"   # a hyphen and its longer relatives


# ---------- Pay ----------

def yearly(amount: float, interval: str) -> int:
    """Convert an hourly, weekly or monthly amount to a yearly one."""
    interval = interval.lower()
    if "hour" in interval:
        amount *= HOURS_PER_YEAR
    elif "week" in interval:
        amount *= 52
    elif "month" in interval:
        amount *= 12
    return round(amount)


_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_DOLLAR = r"(?P<currency>(?<![A-Za-z])(?:USD|US|CAD|CA|C|AUD|AU|A|NZD|NZ|SGD|SG|S|HKD|HK)\s?)?\$\s?"
_PER = r"(?:\s?(?:USD|(?:/|per |an? )\s?(?:hour|hr|year|yr|annum|month)))?"

_RANGE = re.compile(
    rf"{_DOLLAR}(?P<low>{_NUMBER})\s?(?P<low_k>[kK]\b)?{_PER}"
    rf"\s*(?:{DASH}|to\b|and\b)\s*(?:USD\s?|US)?\$?\s?"
    rf"(?P<high>{_NUMBER})\s?(?P<high_k>[kK]\b)?"
)
_SINGLE = re.compile(rf"{_DOLLAR}(?P<low>{_NUMBER})\s?(?P<low_k>[kK]\b)?")

_OTHER_CURRENCY = re.compile(r"^\s?(?:CAD|AUD|NZD|SGD|HKD|MXN)")
_TOO_BIG = re.compile(r"^\s?\+?(?:[mMbB]n?\b|million|billion)")
_NOT_PAY_BEFORE = re.compile(r"sign[- ]on|stipend|revenue|\bARR\b|deal|referral|reimburse|funding|valuation", re.I)
_NOT_PAY_AFTER = re.compile(r"\bARR\b|revenue|deals?\b|stipend|sign[- ]on|reimburse", re.I)
_PAY_WORD = re.compile(r"salary|\bpay\b|compensation|\bbase\b|\brate\b|wage", re.I)
_PER_PERIOD = re.compile(r"^\+?\s?(?:USD\s?)?(?:/|per |an? )\s?(?:hour|hr|year|yr|annum)|^\s?(?:annually|hourly)", re.I)
_COMMISSION = re.compile(r"\bOTE\b|on[- ]target earnings", re.I)


def _to_yearly(value: float, before: str, after: str) -> int | None:
    """Work out whether an amount is yearly, monthly or hourly by its size."""
    nearby = f"{before} {after}".lower()
    if 15_000 <= value <= 2_000_000:
        return round(value)
    if 1_000 <= value < 15_000 and re.search(r"per month|/ ?month|monthly", nearby):
        return yearly(value, "month")
    if 10 <= value <= 300 and (re.search(r"hour|/ ?hr|per hr", nearby) or value % 1 or "usd" in after.lower()[:6]):
        return yearly(value, "hour")
    return None


def _amount(number: str, thousands: str | None) -> float:
    return float(number.replace(",", "")) * (1000 if thousands else 1)


def _has_commission(before: str, after: str) -> bool:
    """Look for "OTE" beside the figure, but not in the next sentence or line."""
    return bool(_COMMISSION.search(before[-40:].split(". ")[-1] + re.split(r"\. |\n", after)[0]))


def _read_match(match: re.Match, text: str) -> Pay | None:
    before, after = text[max(0, match.start() - 60):match.start()], text[match.end():match.end() + 40]
    currency = (match["currency"] or "USD").strip()
    if currency not in ("USD", "US") or _OTHER_CURRENCY.match(after) or _TOO_BIG.match(after):
        return None
    if _NOT_PAY_BEFORE.search(before[-30:]) or _NOT_PAY_AFTER.search(after[:20]):
        return None

    groups = match.groupdict()
    low = _amount(groups["low"], groups["low_k"])
    if "high" not in groups:
        clear = _PAY_WORD.search(before) or _PER_PERIOD.match(after)
        low = _to_yearly(low, before, after) if clear else None
        if low is None:
            return None
        if re.search(r"up to\s*$", before, re.I):
            return Pay(None, low)
        return Pay(low, low, _has_commission(before, after))

    high = _amount(groups["high"], groups["high_k"])
    if groups["high_k"] and low < 1000:         # "$72-90k" means 72k to 90k
        low = _amount(groups["low"], "k")
    context_after = match.group(0) + after      # catches "$40/hour to $50"
    low, high = _to_yearly(low, before, context_after), _to_yearly(high, before, after + match.group(0))
    if low is None or high is None or high < low:
        return None
    return Pay(low, high, _has_commission(before, after))


def find_pay(text: str) -> Pay | None:
    """Find US dollar pay. Several ranges (one per region) become one wide range."""
    for pattern in (_RANGE, _SINGLE):
        found = [pay for match in pattern.finditer(text) if (pay := _read_match(match, text))]
        # Base salary is more useful than a figure that includes commission.
        found = [pay for pay in found if not pay.commission] or found
        if found:
            lows = [pay.low for pay in found]
            return Pay(None if None in lows else min(lows), max(pay.high for pay in found), found[0].commission)
        # Ranges that were rejected (Canadian pay, say) must not be read again as single amounts.
        text = pattern.sub(" ", text)
    return None


# ---------- Which lines are only "nice to have" ----------

_OPTIONAL_HEADING = re.compile(
    r"nice[- ]to[- ]have|preferred|^bonus\b|pluses|\ba plus\b|extra credit|stand out|even better", re.I)
_OTHER_HEADING = re.compile(
    r"^(?:minimum|basic|required|requirements|must|qualifications|responsib|what|who|you|your|we|our|about|"
    r"the role|benefits|perks|compensation|salary|pay)\b|(?:requirements|qualifications|experience|education|skills):$", re.I)
_OPTIONAL_ENDING = re.compile(r"(?:preferred|desired|a plus|a bonus|nice[- ]to[- ]have)\W*$", re.I)


def required_lines(text: str) -> list[str]:
    """Drop lines under headings such as "Nice to have"."""
    kept, optional = [], False
    for line in text.replace("\u2019", "'").splitlines():
        line = line.strip(" \t-*\u2022\u00b7")
        if not line:
            continue
        is_heading = len(line) < 70 and not re.search(r"\d", line) and (
            line.endswith(":") or len(line.split()) <= 7 and not line.endswith("."))
        if is_heading and _OPTIONAL_HEADING.search(line):
            optional = True
        elif is_heading and _OTHER_HEADING.search(line):
            optional = False
        if not optional:
            kept.append(line)
    return kept


def _sentence_around(line: str, start: int, end: int) -> str:
    """The part of a line between the nearest full stops or semicolons."""
    left = max(line.rfind(". ", 0, start), line.rfind(";", 0, start)) + 1
    ends = [spot for spot in (line.find(". ", end), line.find(";", end)) if spot != -1]
    return line[left:min(ends) if ends else len(line)].strip()


# ---------- Years of experience ----------

_WORDS = {word: number for number, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
_YEARS = re.compile(
    rf"(?<![\d.$])\b(?P<low>\d{{1,2}}(?:\.\d)?|{'|'.join(_WORDS)})\s*(?:\(\d+\)\s*)?(?P<plus>\+|plus\b|or more\b)?\s*"
    rf"(?:(?:{DASH}|to)\s*(?:\d{{1,2}}|{'|'.join(_WORDS)})\s*\+?\s*)?(?:or more\s)?(?:years?|yrs?)\b", re.I)
_NOT_EXPERIENCE_AFTER = re.compile(r"^'?\s*(?:of age|old\b|ago\b|in a row|in business|vest|running)", re.I)
_NOT_EXPERIENCE_BEFORE = re.compile(
    r"(?:last|past|next|first|every|founded|combined|we have|we've|our team|our company)\b[^.]{0,30}$", re.I)


def find_years(text: str) -> int | None:
    """The most years any required line asks for. "3-5 years" counts as 3."""
    found = []
    for line in required_lines(text):
        for match in _YEARS.finditer(line):
            before, after = line[:match.start()], line[match.end():]
            sentence = _sentence_around(line, match.start(), match.end())
            if _NOT_EXPERIENCE_AFTER.match(after) or _NOT_EXPERIENCE_BEFORE.search(before):
                continue
            if _OPTIONAL_ENDING.search(sentence):
                continue
            if not match["plus"] and "experience" not in line.lower():
                continue
            low = match["low"].lower()
            found.append(_WORDS[low] if low in _WORDS else int(float(low)))
    return max(found, default=None)


# ---------- Degree ----------

_DEGREE = re.compile(
    r"\b(?:bachelor|master)(?:'?s)?\b(?! of the)|\bph\.?d\b|\b(?:BS|BA|B\.S\.|B\.A\.|BSc|MS)\s?(?:/|\bin\b|degree)|"
    r"\b(?:college|university|undergraduate|graduate|4-year|four-year|technical|associate'?s?|advanced) degree\b|"
    r"\bdegree in\b", re.I)
_DEGREE_FLEXIBLE = re.compile(
    r"equivalent(?:\s+[\w/,-]+){0,5}\s+(?:experience|training|work|skills)|experience equivalent|"
    r"or (?:an? )?equivalent(?!\s+(?:field|degree|discipline|major|subject|technical|quantitative|area))|"
    r"in lieu of|or (?:relevant|related|comparable|commensurate)(?: \w+){0,2} experience|or \d+\+? years|"
    r"high school|\bGED\b|not required|or self[- ]taught", re.I)


def degree_required(text: str) -> bool:
    """True when a degree is required and no equivalent experience is accepted."""
    for line in required_lines(text):
        for match in _DEGREE.finditer(line):
            sentence = _sentence_around(line, match.start(), match.end())
            optional = _OPTIONAL_ENDING.search(sentence) or re.search(r"\bpreferred\b", sentence, re.I)
            if not optional and not _DEGREE_FLEXIBLE.search(line):
                return True
    return False


# ---------- Other signals ----------

_ODD_HOURS = re.compile(
    r"rotating (?:\w+ )?(?:shift|schedule)|(?:night|overnight|graveyard|weekend|third|3rd|swing) shifts?|"
    r"24/7 shift|shift work|shifts? (?:and|or) weekends?|weekend work is|overnight (?:hours|coverage|work)", re.I)
_CONTRACT_TEXT = re.compile(
    r"this is an? (?:[\w-]+ ){0,4}(?:contract|temporary|part-time|fixed[- ]term)\b(?! with)|contract[- ]to[- ]hire|"
    r"\b\d+[- ]month (?:contract|assignment|fixed)|\b1099 (?:contract|position|role)", re.I)
_CRYPTO_PAY = re.compile(
    r"(?:paid|pay|salary|compensation)(?: \w+){0,3} in (?:crypto|cryptocurrency|bitcoin|usdc|usdt|stablecoins?|tokens)\b", re.I)
_ASKS_MONEY = re.compile(r"(?:application|training|registration|onboarding|equipment) fee\b|purchase your own starter", re.I)
_ASKS_SSN = re.compile(r"social security number|bank account (?:number|details)", re.I)


def has_odd_hours(text: str) -> bool:
    return bool(_ODD_HOURS.search(text))


def says_contract(text: str) -> bool:
    return bool(_CONTRACT_TEXT.search(text))


def pays_crypto(text: str) -> bool:
    return bool(_CRYPTO_PAY.search(text))


def asks_for_money(text: str) -> bool:
    return bool(_ASKS_MONEY.search(text))


def mentions_ssn(text: str) -> bool:
    return bool(_ASKS_SSN.search(text))
