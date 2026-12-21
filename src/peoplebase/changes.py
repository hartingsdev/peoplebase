"""What a line in the history changed, field by field, with the labels and values the app shows elsewhere.

Each change has a `shape` that says how to show it:
- `value`: one value before and after. Without a before it was added, without an after removed.
- `items`: several values of a list were removed or added, for example circles.
- `text`: a long text, shown whole before and after.
- `event`: only that something was added, removed or changed, for example the photo.
- `content`: what something that was added or removed as a whole contained.
"""

import json

from . import entries as entry_types
from . import forms, vcard
from .dates import format_date
from .i18n import q, t
from .presence import CHOICES
from .store import NO_EXTRAS
from .vcard import FIELD_LABELS

GENDERS = {"": q("not specified"), "f": q("female"), "m": q("male"), "x": q("non-binary")}
LONG = 60  # characters. Longer texts and those with several lines are shown one below the other.
NAME = q("Name")
# The name is shown only if it changed by itself, for example to "Mum".
NAME_PARTS = ("first_name", "middle_name", "last_name", "nickname", "company")
OTHER = q("Other details")
PARTICIPANTS = q("Who was there?")
EVENTS = {"added": q("added"), "removed": q("removed"), "changed": q("changed")}
RELATIONSHIP_FIELDS = {"since": q("Since"), "until": q("Until"), "custom_label": q("Description")}


def display_value(field: str, value) -> str:
    """A stored value on one line, for comparing after a change made somewhere else."""
    if field in ("birthday", "born", *forms.DATE_FIELDS):
        value = format_date(value)
    elif field == "on_devices":
        value = t(CHOICES[value]) if value else ""
    elif field == "gender":
        value = t(GENDERS[value]) if value else ""
    elif isinstance(value, bool):
        value = t("yes") if value else t("no")
    elif isinstance(value, list):
        value = "; ".join(e if isinstance(e, str) else ", ".join(w for w in e.values() if w) for e in value)
    return value or t("empty")


def _item(value, with_label: bool = True) -> str:
    """One phone number, address or contact method, the way the contact page shows it."""
    if isinstance(value, str):
        return value
    if "city" in value:
        street = value["street"].split("\n")
        place = " ".join(w for w in (value["postal_code"], value["city"]) if w)
        parts = [value["extra"], value["po_box"], *street, place, value["region"], value["country"]]
    else:
        parts = [value["value"]]
    text = ", ".join(w for w in parts if w)
    return f"{text} ({value['label']})" if with_label and value.get("label") else text


def _compare(field: str, label: str, old, new) -> dict | None:
    if isinstance(old, list):
        removed, added = [w for w in old if w not in new], [w for w in new if w not in old]
        if not (removed or added):
            return None  # only the order differs
        if field != "circles" and len(removed) <= 1 and len(added) <= 1:
            pair = removed + added
            same_label = len(pair) == 2 and isinstance(pair[0], dict) and pair[0]["label"] == pair[1]["label"]
            before, after = ([_item(w, not same_label) for w in x] for x in (removed, added))
            return _value(label, before[0] if before else "", after[0] if after else "")
        return {
            "field": label,
            "shape": "items",
            "removed": list(map(_item, removed)),
            "added": list(map(_item, added)),
        }
    before, after = (display_value(field, w) if w or isinstance(w, bool) else "" for w in (old, new))
    return None if before == after else _value(label, before, after)


def _value(label: str, before: str, after: str) -> dict:
    long = any("\n" in w or len(w) > LONG for w in (before, after))
    return {"field": label, "shape": "text" if long else "value", "before": before, "after": after}


def _event(label: str, what: str, note: str = "") -> dict:
    return {"field": label, "shape": "event", "event": what, **({"note": note} if note else {})}


def _fields(labels: dict, old: dict | None, new: dict | None) -> list[dict]:
    """The changes from `old` to `new`. If one of them is missing, what the other one contains."""
    if old and new:
        return [c for f, name in labels.items() if f in old and (c := _compare(f, t(name), old[f], new[f]))]
    whole = old or new
    return [
        {"field": t(name), "shape": "content", "values": _shown(f, whole[f])}
        for f, name in labels.items()
        if whole.get(f)
    ]


def _shown(field: str, value) -> list[str]:
    return list(map(_item, value)) if isinstance(value, list) else [display_value(field, value)]


def _contact(before: str | None, after: str | None) -> list[dict]:
    cards = [vcard.parse(x) if x else None for x in (before, after)]
    old, new = (vcard.as_dict(c) if c else None for c in cards)
    labels = {f: name for f, name in FIELD_LABELS.items() if f != "photo"}
    found = _fields(labels, old, new)
    if old and new and old["name"] != new["name"] and not any(old[f] != new[f] for f in NAME_PARTS):
        found.insert(0, _value(t(NAME), old["name"], new["name"]))
    values = [c and vcard.photo_value(c) for c in cards]
    if values[0] != values[1]:
        what = "removed" if values[1] is None else "added" if values[0] is None else "changed"
        note = t(OLD_PHOTO) if values[0] is not None and vcard.photo_is_gone(cards[0]) else ""
        found.append(_event(t(FIELD_LABELS["photo"]), what, note))
    if all(cards) and vcard.other_details(cards[0]) != vcard.other_details(cards[1]):
        found.append(_event(t(OTHER), "changed"))
    return found


OLD_PHOTO = q("The old photo isn’t kept.")


def _extras(before: dict, after: dict, names: dict) -> list[dict]:
    old, new = ({**NO_EXTRAS, **x} for x in (before, after))
    for x in (old, new):
        x["met_through"] = x["met_through"] and names.get(x["met_through"], t("Deleted contact"))
    return _fields({f: FIELD_LABELS[f] for f in NO_EXTRAS}, old, new)


def _entry(before: dict | None, after: dict | None, names: dict) -> list[dict]:
    kind = entry_types.KINDS[(after or before)["kind"]]

    def shown(e):
        if e is None:
            return None
        values = {f: e.get(f, entry_types.EMPTY[f]) for f in kind.fields}
        if kind.choices:
            values["value"] = t(kind.choices.get(e["value"], e["value"]))
        if "date" in values:
            values["date"] = format_date(values["date"]) if values["date"] else ""
        if "people" in values:
            everyone = entry_types.participants(e)
            values["people"] = sorted(names.get(u, t("Deleted contact")) for u in everyone)
        return values

    labels = {f: PARTICIPANTS if f == "people" else name for f, name in kind.fields.items()}
    return _fields(labels, shown(before), shown(after))


def _relationship(before: dict | None, after: dict | None) -> list[dict]:
    if not (before and after):
        return []  # the line says which one

    def shown(x: dict) -> dict:
        dates = {f: format_date(x[f]) if x.get(f) else "" for f in ("since", "until")}
        return {**dates, "custom_label": x.get("custom_label", "")}

    old, new = shown(before), shown(after)
    return _fields(RELATIONSHIP_FIELDS, old, new)


def of(e: dict, names: dict) -> list[dict]:
    """What one change in the history changed."""
    if e["kind"] == "contact":
        return _contact(e["before"], e["after"])
    before, after = (json.loads(x) if x else None for x in (e["before"], e["after"]))
    if e["kind"] == "extras":
        return _extras(before or {}, after or {}, names)
    if e["kind"] == "entry":
        return _entry(before, after, names)
    if e["kind"] == "relationship":
        return _relationship(before, after)
    if e["kind"] == "me":
        old, new = (names.get(u, "") if u else "" for u in (before, after))
        return [c] if (c := _compare("me", t("This is me"), old, new)) else []
    return []  # which pairs are not the same person is only bookkeeping


def as_text(groups: list[dict]) -> list[str]:
    """The changes in one line each, for an AI."""
    lines = []
    for g in groups:
        heading = ": ".join(w for w in (g["name"], g["text"]) if w)
        if not g["changes"]:
            lines.append(heading)
        lines += [f"{heading}: {_line(c)}" if heading else _line(c) for c in g["changes"]]
    return lines


def _line(c: dict) -> str:
    field, shape = c["field"], c["shape"]
    if shape == "event":
        return f"{field}: {t(EVENTS[c['event']])}"
    if shape == "content":
        return f"{field}: {', '.join(c['values'])}"
    if shape == "items":
        parts = [t("{value} removed", value=", ".join(c["removed"])) if c["removed"] else ""]
        parts.append(t("{value} added", value=", ".join(c["added"])) if c["added"] else "")
        return f"{field}: {', '.join(w for w in parts if w)}"
    if not c["before"]:
        text = t("{value} added", value=c["after"])
    elif not c["after"]:
        text = t("{value} removed", value=c["before"])
    else:
        text = f"{c['before']} → {c['after']}"
    return f"{field}: {text}"
