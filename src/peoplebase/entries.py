"""What a person can have several of.

All kinds live in the same table and use the same fields. A new kind only needs one line in KINDS,
then form, history, search, export and MCP know it.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from .dates import TIMEZONE, parse_date, parse_yearly
from .i18n import capitalized, q, t
from .vcard import InvalidInput, check

EMPTY = {
    "title": "",
    "date": "",
    "value": "",
    "place": "",
    "text": "",
    "done": False,
    "yearly": False,
    "people": [],
}


@dataclass(frozen=True)
class EntryKind:
    name: str  # Source texts, translated when shown
    plural: str
    icon: str
    fields: dict[str, str]  # Field -> label, the first one is required
    newest_first: bool = True
    choices: dict[str, str] = field(default_factory=dict)  # What `value` may be, the first one is the default


KINDS = {
    "moment": EntryKind(
        q("moment"),
        q("Moments"),
        "spark",
        {
            "value": q("What was it?"),
            "title": q("Title"),
            "date": q("When"),
            "place": q("Where?"),
            "people": q("Who else was there?"),
            "text": q("More details"),
        },
        choices={
            "meetup": q("Met up"),
            "call": q("Called"),
            "message": q("Wrote"),
            "other": q("Something else"),
        },
    ),
    "fact": EntryKind(q("fact"), q("Facts"), "info", {"title": q("Fact")}, False),
    "interest": EntryKind(q("interest"), q("Interests"), "heart", {"title": q("Interest")}, False),
    "note": EntryKind(q("note"), q("Notes"), "note", {"text": q("Note"), "date": q("Date")}),
    "event": EntryKind(
        q("event"),
        q("Events"),
        "flag",
        {
            "title": q("What happened?"),
            "date": q("When"),
            "yearly": q("Every year"),
            "people": q("Who else is it about?"),
            "text": q("More details"),
        },
    ),
    "promise": EntryKind(
        q("promise"),
        q("Promises"),
        "check",
        {
            "title": q("What did you promise?"),
            "date": q("Due"),
            "text": q("More details"),
            "done": q("Done"),
        },
        False,
    ),
    "gift": EntryKind(
        q("gift idea"),
        q("Gift ideas"),
        "gift",
        {
            "title": q("Idea"),
            "value": q("Price"),
            "date": q("When"),
            "text": q("More details"),
            "done": q("Already given"),
        },
    ),
    "pet": EntryKind(
        q("pet"),
        q("Pets"),
        "paw",
        {"title": q("Name"), "value": q("Kind of animal"), "text": q("More details")},
        False,
    ),
    "link": EntryKind(q("link"), q("Links"), "chain", {"title": q("Title"), "value": q("Address")}, False),
}


# A short line about a person. The same one twice says nothing new.
ONCE = ("fact", "interest")


def same(a: dict, b: dict) -> bool:
    return a["kind"] == b["kind"] and a["title"].casefold() == b["title"].casefold()


def checked(kind: str, details: dict) -> dict:
    """A complete entry made from the details, or an error message people understand."""
    if kind not in KINDS:
        raise InvalidInput(t("Unknown type. Choose one of: {types}.", types=", ".join(KINDS)))
    fields, name = KINDS[kind].fields, capitalized(t(KINDS[kind].name))
    if unexpected := details.keys() - fields.keys():
        raise InvalidInput(
            t("{entry}: {fields} can’t be used here.", entry=name, fields=", ".join(sorted(unexpected)))
        )
    e = dict(EMPTY)
    for f in ("title", "value", "place", "text"):
        e[f] = check(fields.get(f, f), details.get(f), multiline=f == "text")
    if choices := KINDS[kind].choices:
        e["value"] = e["value"] or next(iter(choices))
        if e["value"] not in choices:
            raise InvalidInput(t("Unknown type. Choose one of: {types}.", types=", ".join(choices)))
    e["yearly"] = bool(details.get("yearly"))
    if e["yearly"]:
        e["date"] = parse_yearly(details.get("date"))
        if not e["date"]:
            raise InvalidInput(t("{entry}: every year needs a day and month, like 6 May.", entry=name))
    else:
        e["date"] = parse_date(details.get("date"))
    e["done"] = bool(details.get("done"))
    e["people"] = list(details.get("people") or [])
    required = next(iter(fields))
    if not e[required]:
        raise InvalidInput(t("{entry}: “{field}” is missing.", entry=name, field=t(fields[required])))
    if kind in ("note", "moment") and not e["date"]:
        e["date"] = datetime.now(TIMEZONE).date().isoformat()
    if kind == "link" and not e["value"].lower().startswith(("https://", "http://")):
        raise InvalidInput(t("Link: the address has to start with https:// or http://."))
    return e


def due_order(e: dict) -> tuple[bool, str]:
    """By date, without a date last. A month or year is due at its end, "~" sorts after every digit."""
    return not e["date"], (e["date"] + "~" * 10)[:10]


def overdue(e: dict, today: str) -> bool:
    """A month or year is over only when all of it is."""
    return bool(e["date"]) and not e["done"] and e["date"] < today[: len(e["date"])]


def ordered(kind: str, items: list[dict]) -> list[dict]:
    if KINDS[kind].newest_first:
        items = sorted(items, key=lambda e: (e["date"], e["id"]), reverse=True)
    else:
        items = sorted(items, key=lambda e: (due_order(e), e["id"]))
    return sorted(items, key=lambda e: e["done"])


def last_contact(moments: list[dict], today: str) -> dict | None:
    """The latest of the moments, newest first, that isn't in the future. A month or year counts as soon as
    it has begun."""
    for m in moments:
        if m["date"] <= today[: len(m["date"])]:
            return {"date": m["date"], "type": m["value"], "title": m["title"]}
    return None


def participants(e: dict) -> set[str]:
    """Everyone an entry belongs to. Only moments and events can have more than one."""
    return {e["uid"], *e.get("people", ())}


def shared(e: dict, seen_from: str, everyone: Iterable[str]) -> dict:
    """`e` with the same participants, `seen_from` first. `everyone` decides whom to leave out."""
    return {**e, "uid": seen_from, "people": sorted((participants(e) - {seen_from}) & set(everyone))}


def without(e: dict, uid: str) -> dict | None:
    """`e` as if `uid` had never been part of it. None if nobody is left."""
    rest = participants(e) - {uid}
    return shared(e, min(rest), rest) if rest else None


def summary(e: dict) -> str:
    choice = KINDS[e["kind"]].choices.get(e["value"])
    text = e["title"] or e["text"].split("\n")[0] or (t(choice) if choice else "")
    return text if len(text) <= 60 else text[:59] + "…"
