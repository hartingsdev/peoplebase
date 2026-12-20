"""Two versions of one card that were changed apart from each other, joined property by property.

A property is every line of one name together, all TEL lines for example, with their labels. A device sends
the whole card, so a property it didn't touch looks the same as in the version it started from.
"""

from . import vcard
from .changes import NAME, _item, display_value
from .i18n import q, t
from .vcard import FIELD_LABELS

# Written anew by every program that saves the card. They say nothing about the person.
VOLATILE = {"version", "prodid", "rev", "uid"}
LABEL = "x-ablabel"
PHOTO = q("A photo")

# What the owner chooses between: (key, label, properties). Every other property is a choice of its own.
CHOICES = (
    ("name", NAME, ("n", "fn", "sort-string")),
    ("nickname", FIELD_LABELS["nickname"], ("nickname",)),
    ("company", FIELD_LABELS["company"], ("org",)),
    ("job", FIELD_LABELS["job"], ("title",)),
    ("birthday", FIELD_LABELS["birthday"], ("bday",)),
    ("phones", FIELD_LABELS["phones"], ("tel",)),
    ("emails", FIELD_LABELS["emails"], ("email",)),
    ("addresses", FIELD_LABELS["addresses"], ("adr",)),
    ("contact_methods", FIELD_LABELS["contact_methods"], ("url", "impp")),
    ("circles", FIELD_LABELS["circles"], ("categories",)),
    ("note", FIELD_LABELS["note"], ("note",)),
    ("photo", FIELD_LABELS["photo"], ("photo",)),
)
KNOWN = {prop for _, _, props in CHOICES for prop in props}


def _lines(card, prop: str) -> list:
    """Labels count with the line they belong to. Only a label without one is a property of its own."""
    if prop != LABEL:
        return list(card.contents.get(prop, []))
    groups = {(z.group or "").lower() for p, lines in card.contents.items() if p != LABEL for z in lines}
    return [z for z in card.contents.get(LABEL, []) if not z.group or z.group.lower() not in groups]


def _plain(value) -> str:
    return repr(sorted(vars(value).items())) if hasattr(value, "__dict__") else str(value)


def _same_form(card, props) -> list:
    """The content of these properties, no matter how a program spells, orders or groups it."""
    result = []
    for prop in props:
        for line in _lines(card, prop):
            label = vcard._label_line(card, line) if prop != LABEL else None
            params = sorted((k.upper(), sorted(w.upper() for w in v)) for k, v in line.params.items())
            result.append((prop, params, _plain(line.value), label and _plain(label.value)))
    return sorted(result)


def _properties(*cards) -> set[str]:
    return {p for card in cards for p in card.contents if p != LABEL} - VOLATILE | {LABEL}


def joined(base: str, here: str, there: str) -> tuple[str | None, set[str]]:
    """`here` with what changed from `base` to `there`. None if both changed something differently,
    with the properties that contradict each other."""
    old, ours, theirs = (vcard.parse(x) for x in (base, here, there))
    take, contradicting = set(), set()
    for prop in sorted(_properties(old, ours, theirs)):
        b, h, w = (_same_form(c, [prop]) for c in (old, ours, theirs))
        if w == b or w == h:
            continue
        if h == b:
            take.add(prop)
        else:
            contradicting.add(prop)
    if contradicting:
        return None, contradicting
    return (combined(here, there, take) if take else here), set()


def combined(here: str, there: str, props) -> str:
    """`here` with the given properties as `there` has them."""
    card, other = vcard.parse(here), vcard.parse(there)
    vcard._rename_groups(card, other)
    for prop in props:
        for line in _lines(card, prop):
            card.contents[prop].remove(line)
            label = prop != LABEL and vcard._label_line(card, line)
            if label:
                card.contents[LABEL] = [z for z in card.contents[LABEL] if z is not label]
        for line in _lines(other, prop):
            if prop == LABEL:
                card.contents.setdefault(LABEL, []).append(line)
            else:
                vcard._adopt(card, other, line)
    for prop in [p for p, lines in card.contents.items() if not lines]:
        del card.contents[prop]
    return card.serialize()


def _choices(*cards) -> list[tuple[str, str, tuple[str, ...]]]:
    others = sorted(_properties(*cards) - KNOWN)
    return [*CHOICES, *((f"x-{p}", p.upper(), (p,)) for p in others)]


def differences(here: str, there: str) -> list[dict]:
    """What the owner can choose between, in words: only what differs."""
    cards = [vcard.parse(x) for x in (here, there)]
    rows = []
    for key, label, props in _choices(*cards):
        if _same_form(cards[0], props) == _same_form(cards[1], props):
            continue
        here_shown, there_shown = (_shown(key, c, props) for c in cards)
        name = label if key.startswith("x-") else t(label)  # unknown properties go by their own name
        rows.append({"key": key, "label": name, "props": props, "here": here_shown, "there": there_shown})
    return rows


def _shown(key: str, card, props) -> list[str]:
    if key.startswith("x-"):
        return [vcard._line_text(z) for p in props for z in _lines(card, p) if vcard._line_text(z)]
    if key == "photo":
        return [t(PHOTO)] if vcard.photo(card) else []
    k = vcard.as_dict(card)
    if key == "name":
        parts = " ".join(w for w in (k["first_name"], k["middle_name"], k["last_name"]) if w)
        return [k["name"] if not parts or parts == k["name"] else f"{k['name']} ({parts})"]
    if key == "company":
        return [w for w in [", ".join(w for w in (k["company"], k["department"]) if w)] if w]
    value = k[key]
    if isinstance(value, list):
        return [_item(w) for w in value]
    return [display_value(key, value)] if value else []


def chosen(here: str, there: str, keys) -> str:
    """`here` with what the owner took from `there`."""
    props = [p for r in differences(here, there) if r["key"] in keys for p in r["props"]]
    return combined(here, there, props) if props else here
