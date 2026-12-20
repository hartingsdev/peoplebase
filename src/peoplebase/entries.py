"""What a person can have several of.

All kinds live in the same table and use the same fields. A new kind only needs one line in KINDS,
then form, history, search, export and MCP know it.
"""

from dataclasses import dataclass
from datetime import date

from .dates import parse_date
from .i18n import capitalized, q, t
from .vcard import InvalidInput, check

EMPTY = {"title": "", "date": "", "value": "", "text": "", "done": False}


@dataclass(frozen=True)
class EntryKind:
    name: str  # Source texts, translated when shown
    plural: str
    icon: str
    fields: dict[str, str]  # Field -> label, the first one is required
    newest_first: bool = True


KINDS = {
    "note": EntryKind(q("note"), q("Notes"), "note", {"text": q("Note"), "date": q("Date")}),
    "event": EntryKind(
        q("event"),
        q("Events"),
        "flag",
        {"title": q("What happened?"), "date": q("When"), "text": q("More details")},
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
    for field in ("title", "value", "text"):
        e[field] = check(fields.get(field, field), details.get(field), multiline=field == "text")
    e["date"] = parse_date(details.get("date"))
    e["done"] = bool(details.get("done"))
    required = next(iter(fields))
    if not e[required]:
        raise InvalidInput(t("{entry}: “{field}” is missing.", entry=name, field=t(fields[required])))
    if kind == "note" and not e["date"]:
        e["date"] = date.today().isoformat()
    if kind == "link" and not e["value"].lower().startswith(("https://", "http://")):
        raise InvalidInput(t("Link: the address has to start with https:// or http://."))
    return e


def ordered(kind: str, items: list[dict]) -> list[dict]:
    items = sorted(items, key=lambda e: (e["date"], e["id"]), reverse=KINDS[kind].newest_first)
    return sorted(items, key=lambda e: e["done"])


def summary(e: dict) -> str:
    text = e["title"] or e["text"].split("\n")[0]
    return text if len(text) <= 60 else text[:59] + "…"
