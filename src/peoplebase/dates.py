"""Dates as precise as known: a year, a month or a day.

Stored as `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, so they sort correctly by themselves.
"""

import re
from datetime import date
from zoneinfo import ZoneInfo

from .i18n import in_all_languages, q, t
from .vcard import YEARS, InvalidInput

# What "today" means, wherever the clock of the computer is set to.
TIMEZONE = ZoneInfo("Europe/Berlin")

MONTHS = (
    *(q("January"), q("February"), q("March"), q("April"), q("May"), q("June")),
    *(q("July"), q("August"), q("September"), q("October"), q("November"), q("December")),
)
WEEKDAYS = (
    *(q("Monday"), q("Tuesday"), q("Wednesday"), q("Thursday"), q("Friday")),
    *(q("Saturday"), q("Sunday")),
)
# Names are understood in every language.
_MONTH_NUMBERS = {
    name.lower(): number for number, source in enumerate(MONTHS, 1) for name in in_all_languages(source)
}
# With digits only, the day always comes before the month, never the American order.
_PATTERNS = (
    r"(?P<y>\d{4})(?:-(?P<m>\d{1,2})(?:-(?P<d>\d{1,2}))?)?",
    r"(?:(?P<d>\d{1,2})[./]\s*)?(?P<m>\d{1,2})[./]\s*(?P<y>\d{4})",
    r"(?:(?P<d>\d{1,2})(?:\.|st|nd|rd|th)?\s*)?(?P<m>[^\W\d_]+)\.?\s+(?P<y>\d{4})",
    r"(?P<m>[^\W\d_]+)\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y>\d{4})",
)


def _month(given: str | None) -> int | None:
    """A number, the name of a month or its unambiguous beginning, for example `sep`."""
    if not given or given.isdecimal():
        return int(given) if given else None
    if given in _MONTH_NUMBERS:
        return _MONTH_NUMBERS[given]
    candidates = {
        number for name, number in _MONTH_NUMBERS.items() if len(given) >= 3 and name.startswith(given)
    }
    if len(candidates) != 1:
        raise ValueError
    return candidates.pop()


# Day and month without a year, for what comes round every year.
_DAY_PATTERNS = (
    r"--(?P<m>\d\d)-(?P<d>\d\d)",
    r"(?P<d>\d{1,2})[./]\s*(?P<m>\d{1,2})\.?",
    r"(?P<d>\d{1,2})(?:\.|st|nd|rd|th)?\s*(?P<m>[^\W\d_]+)\.?",
    r"(?P<m>[^\W\d_]+)\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?",
)


def parse_yearly(entered) -> str:
    """A date that comes round every year: with its year, or as `--MM-DD`. Empty if day or month is missing."""
    text = str(entered or "").strip().lower()
    for pattern in _DAY_PATTERNS:
        if match := re.fullmatch(pattern, text):
            try:
                month, day = _month(match["m"]), int(match["d"])
                date(2000, month, day)  # a leap year, so that 29 February is allowed
            except ValueError:
                break
            return f"--{month:02}-{day:02}"
    try:
        full = parse_date(text)
    except InvalidInput:
        return ""
    return full if len(full) == 10 else ""


def parse_date(entered) -> str:
    """Reads the usual notations of all languages, no matter which one is set. Empty stays empty."""
    text = str(entered or "").strip().lower()
    if not text:
        return ""
    for pattern in _PATTERNS:
        if not (match := re.fullmatch(pattern, text)):
            continue
        parts = match.groupdict()
        try:
            year, month, day = int(parts["y"]), _month(parts["m"]), parts["d"] and int(parts["d"])
            date(year, month or 1, day or 1)
        except ValueError:
            break
        if year not in YEARS:
            break
        return f"{year}" + (f"-{month:02}" if month else "") + (f"-{day:02}" if day else "")
    raise InvalidInput(
        t("“{text}” isn’t a date. You can write 2014, Sep 2014 or 1 Sep 2014, for example.", text=entered)
    )


def format_date(iso: str) -> str:
    """`2014-09-01` becomes `1 September 2014`, `2014-09` `September 2014` and `--05-06` `6 May`.

    An estimated year such as `~1980` becomes `around 1980`."""
    if iso.startswith("~"):
        return t("around {year}", year=iso[1:])
    if iso.startswith("--"):
        return t("{day} {month}", day=int(iso[-2:]), month=t(MONTHS[int(iso[2:4]) - 1]))
    year, month, day = [*iso.split("-"), "", ""][:3]
    if not month:
        return year
    month = t(MONTHS[int(month) - 1])
    if not day:
        return t("{month} {year}", month=month, year=year)
    return t("{day} {month} {year}", day=int(day), month=month, year=year)
