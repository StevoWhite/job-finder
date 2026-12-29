# Job Finder

A Python program that reads public job feeds, checks each posting against written rules, and saves a daily shortlist. It gives a reason for every decision. It runs on Python alone, with no outside packages and no AI service calls, so the same job always gets the same answer.

I built it because job sites kept showing me posts that didn't fit. I wanted my own rules applied the same way every time, with a reason I could check.

It reads 174 company job boards on Greenhouse, Lever and Ashby. No login is needed.

## Run it

You need Python 3.11 or newer.

| To do this | Windows | Command line |
|---|---|---|
| Find today's jobs | Double-click `Run Job Finder.bat` | `python -m jobfinder` |
| Try it on made-up jobs | | `python -m jobfinder --sample` |
| Run the tests | | `python -m unittest` |

Each run saves two files in `output`:

- `shortlist-DATE.html` has the new jobs, with links and reasons. It opens by itself.
- `all-decisions-DATE.csv` lists every job in a target role, including the skipped ones, so the rules can be checked.

## Change what it does

- `rules.toml`: pay, experience, job titles and places
- `companies.toml`: which companies to read
- `applied.csv`: jobs already applied to, which are skipped

## How it works

```
companies.toml -> feeds.py -> rules.py -> store.py -> report.py
                  download    judge and    hide jobs   web page
                  and tidy    merge copies  shown before and CSV
```

| File | Job |
|---|---|
| `models.py` | The shapes of data the other files share: `Job`, `Pay`, `Decision`, `Result` |
| `feeds.py` | Downloads each feed and turns its format into `Job` objects |
| `extract.py` | Finds pay, years of experience and degree rules in the description text |
| `places.py` | Works out whether a job is remote, hybrid or on-site, and where |
| `rules.py` | Runs each rule, picks the verdict, merges duplicates and ranks |
| `store.py` | Remembers shown jobs in a SQLite database |
| `report.py` | Writes the web page and the CSV |
| `__main__.py` | Runs the steps in order |

To follow one job through the code, start at `run()` in `__main__.py`, then read `decide()` in `rules.py`.

## How I built it

The idea, the rules and the priorities are mine. I started from my own job search and wrote down exactly what makes a job worth my time: pay, location, experience, degree requirements and the kind of work. I also set the line between a job that clearly fits, one I should look at myself, and one to skip.

Then I directed AI coding tools to turn those rules into code, the way a lead hands a clear spec to a developer. They wrote much of the Python. I decided what the program should do, and 30 automated tests check that it follows the rules.

## Design choices

**The strictest rule wins.** Each rule answers "meets", "ask" or "skip" with a reason. `Verdict` is a number from 0 to 2, so `max()` picks the final answer.

**Unclear means ask.** Most Greenhouse posts give pay and workplace only in the text. When the program can't find a fact, it asks instead of guessing.

**Judge first, then remove duplicates.** A company may post one job in New York and again in Atlanta. Merging first could keep the New York copy and lose the job, so every copy is judged and the best one is kept.

**One bad feed can't stop the run.** Each company is read separately, and failures are listed at the bottom of the page.

**Jobs can come back.** A job is shown on one day only, unless its verdict improves, such as when a company adds pay to the post.

**Text from the internet isn't trusted.** Titles are escaped before they reach the web page, only web addresses become links, and the CSV stops Excel from running text that looks like a formula.

## Limits

- It reads descriptions with text patterns, so unusual wording can be missed.
- It can't tell whether a job is routine or interesting, or answer application form questions.
- It only sees the companies in `companies.toml`.
