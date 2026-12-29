"""Remember which jobs were already shown, in a small SQLite database file."""

import sqlite3
from pathlib import Path

from .models import Result, Verdict

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    key           TEXT PRIMARY KEY,
    company       TEXT NOT NULL,
    title         TEXT NOT NULL,
    url           TEXT NOT NULL,
    first_seen    TEXT NOT NULL,
    last_seen     TEXT NOT NULL,
    verdict       INTEGER NOT NULL,
    shown_on      TEXT,
    shown_verdict INTEGER
)
"""


class JobStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute(SCHEMA)

    def close(self):
        self.db.close()

    def choose_new(self, results: list[Result], today: str) -> list[Result]:
        """Record every job and return the ones to show today.

        A job is shown when it's new, when it was first shown today (so a second
        run on the same day gives the same list), or when its verdict improved,
        for example because the company added pay to the posting.
        """
        chosen = []
        with self.db:       # saves everything together, or nothing if there's an error
            for result in results:
                shown = self._last_shown(result.keys)
                verdict = result.decision.verdict
                show = verdict is not Verdict.SKIP and (
                    shown is None or shown[0] == today or verdict < shown[1])
                if show:
                    chosen.append(result)
                self._save(result, today, show)
        return chosen

    def _last_shown(self, keys: list[str]) -> tuple[str, int] | None:
        rows = []
        for key in keys:
            rows += self.db.execute(
                "SELECT shown_on, shown_verdict FROM jobs WHERE key = ? AND shown_on IS NOT NULL", (key,))
        return (max(row[0] for row in rows), min(row[1] for row in rows)) if rows else None

    def _save(self, result: Result, today: str, show: bool):
        verdict = int(result.decision.verdict)
        for job in [result.job, *result.duplicates]:
            self.db.execute(
                """INSERT INTO jobs VALUES (:key, :company, :title, :url, :today, :today, :verdict, :on, :shown)
                   ON CONFLICT(key) DO UPDATE SET
                       last_seen = :today, verdict = :verdict, title = :title, url = :url,
                       shown_on = COALESCE(:on, shown_on),
                       shown_verdict = COALESCE(:shown, shown_verdict)""",
                {"key": job.key, "company": job.company, "title": job.title, "url": job.url, "today": today,
                 "verdict": verdict, "on": today if show else None, "shown": verdict if show else None})
