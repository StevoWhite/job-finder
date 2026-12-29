"""The shapes of data that the other files pass to each other."""

from dataclasses import dataclass, field
from enum import IntEnum


class Verdict(IntEnum):
    """Ordered from best to worst, so max() gives the strictest answer."""

    MEETS = 0
    ASK = 1
    SKIP = 2

    @property
    def label(self) -> str:
        return ("Meets my rules", "Ask me", "Skip")[self]


@dataclass(frozen=True)
class Pay:
    """Yearly pay in US dollars. `low` is None when a post only says "up to"."""

    low: int | None
    high: int
    commission: bool = False

    def __str__(self) -> str:
        if self.low is None:
            return f"Up to ${self.high:,}"
        if self.low == self.high:
            return f"${self.low:,}"
        return f"${self.low:,} to ${self.high:,}"


@dataclass
class Job:
    """One posting, in the same shape whichever feed it came from."""

    source: str                 # "greenhouse", "lever" or "ashby"
    board: str                  # the company's name in the feed address
    job_id: str
    company: str
    title: str
    url: str
    locations: list[str]
    text: str                   # the description as plain text
    workplace: str | None = None        # "remote", "hybrid", "onsite" or None
    employment_type: str = ""
    country: str = ""
    pay: Pay | None = None
    posted: str = ""            # YYYY-MM-DD

    @property
    def key(self) -> str:
        """A permanent ID, used to remember which jobs were already shown."""
        return f"{self.source}:{self.board}:{self.job_id}"


@dataclass
class Decision:
    """What the rules said about one job, and why."""

    verdict: Verdict
    reasons: list[str]
    track: int = 0              # 1 top priority, 2 strong bridge, 3 pay raise, 0 none
    stepping_stone: bool = False


@dataclass
class Result:
    """A job, its decision, and any duplicates folded into it."""

    job: Job
    decision: Decision
    duplicates: list[Job] = field(default_factory=list)

    @property
    def keys(self) -> list[str]:
        return [self.job.key] + [job.key for job in self.duplicates]
