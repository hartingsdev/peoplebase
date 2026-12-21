"""Reads and changes vCards. Whatever nobody here knows stays untouched."""

import logging
import re
from base64 import b64decode, b64encode
from datetime import date
from urllib.parse import quote, unquote

import vobject
from vobject.base import registerBehavior
from vobject.icalendar import stringToTextValues
from vobject.vcard import Address, Name, Photo, VCardBehavior, VCardTextBehavior

from .i18n import in_all_languages, q, t
from .photo_archive import GONE
from .text import number

FIELD_LABELS = {
    "first_name": q("First name"),
    "middle_name": q("Middle name"),
    "last_name": q("Last name"),
    "nickname": q("Nickname"),
    "company": q("Company"),
    "department": q("Department"),
    "job": q("Job"),
    "birthday": q("Birthday"),
    "phones": q("Phone"),
    "emails": q("Email"),
    "addresses": q("Address"),
    "contact_methods": q("Contact methods"),
    "circles": q("Circles"),
    "photo": q("Photo"),
    "born": q("Birthday"),
    "how_met": q("How you met"),
    "met_on": q("Met on"),
    "met_place": q("Met in"),
    "met_through": q("Met through"),
    "food": q("Food"),
    "photos_link": q("Link to photos"),
    "note": q("Note"),
    "gender": q("Gender"),
    "deceased": q("Deceased"),
    "death_date": q("Date of death"),
    "death_yearly": q("Remembered every year"),
    "skipped": q("Skipped"),
    "on_devices": q("On your devices"),
    "no_birthday_event": q("Not in the birthday calendar"),
    "archived": q("Archived"),
    "no_relationship": q("No relationship needed"),
}
# Can also be in stored cards, in the language of that time.
NO_NAME = q("No name")
UNREADABLE = q("Unreadable contact")
SIMPLE = {"nickname": "nickname", "job": "title", "company": "org", "department": "org"}
ORGANIZATION = ("company", "department")  # both are in the same line, separated by a semicolon
NAME_PARTS = {"first_name": "given", "middle_name": "additional", "last_name": "family"}
LISTS = {"phones": "tel", "emails": "email", "addresses": "adr"}
ADDRESS_PARTS = {
    "po_box": "box",
    "extra": "extended",
    "street": "street",
    "postal_code": "code",
    "city": "city",
    "region": "region",
    "country": "country",
}
FIELDS = {*SIMPLE, *NAME_PARTS, *LISTS, "birthday", "note", "circles", "contact_methods"}

# In this order: the first match counts.
TYPE_TO_LABEL = {
    "cell": q("Mobile"),
    "mobile": q("Mobile"),
    "fax": q("Fax"),
    "home": q("Home"),
    "work": q("Work"),
}
# Written differently than with one capital letter at the start.
SERVICES = {"whatsapp": "WhatsApp"}
IN_ADDRESSES = "@:/?=&+!$'()*,;~"  # stay as they are in the address of a contact method
# When reading, the words of all languages count.
LABEL_TO_TYPE = {
    word: vcard_type.upper()
    for vcard_type, label in TYPE_TO_LABEL.items()
    if vcard_type != "mobile"
    for word in in_all_languages(label)
}

IMAGE_TYPES = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF8": "image/gif"}


YEARS = range(1800, 2201)
# XML doesn't allow these characters. One of them makes the response to a device unreadable.
FORBIDDEN_CHARS = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")

log = logging.getLogger(__name__)


class InvalidInput(ValueError):
    """A value isn't acceptable. The message is meant for people."""


# Simple texts. Every other field may have a structure of its own.
TEXTS = ("UID", "BDAY", "NOTE", "TITLE", "TEL", "EMAIL", "X-ABLABEL")


class _Untouched(VCardTextBehavior):
    """Leaves fields with their own structure as they are. vobject would escape their separators."""

    @classmethod
    def decode(cls, line):
        if line.name not in TEXTS and "\n" not in line.value:
            return  # stays marked as encoded and is written back like that
        super().decode(line)


class _Photo(Photo):
    """Version 4.0 has the image in an address: `data:image/jpeg;base64,…`"""

    @classmethod
    def decode(cls, line):
        if not line.value.startswith("data:"):
            super().decode(line)


VCardBehavior.defaultBehavior = _Untouched
registerBehavior(_Untouched, "NICKNAME", default=True)
registerBehavior(_Photo, "PHOTO", default=True)


def parse(text: str):
    return vobject.readOne(text)


def cleaned(text: str, uid: str) -> str:
    """Adds missing required values and removes forbidden characters. Otherwise the text stays the same."""
    try:
        card = parse(text)
        before = card.serialize(validate=False)
    except Exception:  # noqa: BLE001 - vobject raises different things for different errors
        return text  # Radicale rejects unreadable cards itself.
    if not _text(getattr(getattr(card, "uid", None), "value", "")):
        card.contents.pop("uid", None)
        card.add("uid").value = uid
    if _is_nameless(current := _display_name(card)):
        card.contents.pop("fn", None)
        company, department = _organization(card)
        card.add("fn").value = _full_name(card) or company or department or current or t(NO_NAME)
    after = FORBIDDEN_CHARS.sub("", card.serialize())
    return text if after == before else after


def _is_version_4(card) -> bool:
    """Some things are written differently there. Cards keep the version they came with."""
    return _text(getattr(getattr(card, "version", None), "value", "")).startswith("4")


# --- Reading --------------------------------------------------------------


def _text(value) -> str:
    if isinstance(value, bytes):
        value = value.decode(errors="replace")
    if isinstance(value, (list, tuple)):
        return " ".join(part for part in map(_text, value) if part)
    return FORBIDDEN_CHARS.sub("", str(value or "")).strip()


def _line_text(line) -> str:
    """The text of a line, also of one that is kept as it was written."""
    if line.encoded and isinstance(line.value, str):
        return _text(stringToTextValues(line.value, listSeparator=None)[0])
    return _text(line.value)


def birthday(card) -> str | None:
    """`YYYY-MM-DD`, or `--MM-DD` if the year is unknown. None if it can't be read."""
    line = getattr(card, "bday", None)
    if line is None:
        return None
    match = re.match(r"(\d{4}|--)-?(\d{2})-?(\d{2})(?:T.*)?$", _text(line.value))
    if not match:
        return None
    year, month, day = match.groups()
    # Apple writes 1604 and a parameter of its own if the year is missing.
    # Other programs use years like 0001 for that.
    if year != "--" and (int(year) not in YEARS or year in line.params.get("X-APPLE-OMIT-YEAR", [])):
        year = "--"
    try:
        date(2000 if year == "--" else int(year), int(month), int(day))
    except ValueError:
        return None
    return f"--{month}-{day}" if year == "--" else f"{year}-{month}-{day}"


def has_day(birthday: str) -> bool:
    """Whether the day and the month are known, as in `1990-05-06` and `--05-06`, but not in `1990-05`."""
    return len(birthday) == 10 or birthday.startswith("--")


def _display_name(card) -> str:
    return _text(getattr(getattr(card, "fn", None), "value", ""))


def _is_nameless(name: str) -> bool:
    return not name or name in in_all_languages(NO_NAME)


def display_name(card) -> str:
    name = _display_name(card)
    return t(NO_NAME) if _is_nameless(name) else name


def _full_name(card) -> str:
    name = getattr(getattr(card, "n", None), "value", None)
    parts = ("prefix", "given", "additional", "family", "suffix")
    return " ".join(text for part in parts if (text := _text(getattr(name, part, ""))))


def _label_line(card, line):
    if line.group:
        for label in card.contents.get("x-ablabel", []):
            if (label.group or "").lower() == line.group.lower():
                return label
    return None


def _types(line) -> list[str]:
    """In version 2.1 they can stand alone: `TEL;CELL:`"""
    return [w for value in line.params.get("TYPE", []) for w in value.split(",")] + line.singletonparams


def _label_and_type(card, line) -> tuple[str, str | None]:
    """The label as it is shown. Only common ones have a type, they have a different name in every language."""
    custom = _label_line(card, line)
    if custom is not None:
        value = _text(custom.value)
        apple = re.fullmatch(r"_\$!<(.*)>!\$_", value)
        if not apple:
            return value, None
        vcard_types, fallback = {apple[1].lower()}, apple[1]
    else:
        vcard_types, fallback = {w.lower() for w in _types(line)}, ""
    source = next((label for vcard_type, label in TYPE_TO_LABEL.items() if vcard_type in vcard_types), None)
    return (t(source), LABEL_TO_TYPE[source]) if source else (fallback, None)


def _label(card, line) -> str:
    return _label_and_type(card, line)[0]


def _has_label(card, line, label: str) -> bool:
    """A common label is the same in every language. Custom ones are compared by their exact text."""
    current, vcard_type = _label_and_type(card, line)
    return current == label or (vcard_type is not None and LABEL_TO_TYPE.get(label) == vcard_type)


def _address_part(address: Address, part: str) -> str:
    """DAVx5 writes the lines of a street as a list."""
    value = getattr(address, part)
    return "\n".join(map(_text, value)) if part == "street" and isinstance(value, list) else _text(value)


def _value(line):
    if line.name == "ADR":
        return {field: _address_part(line.value, part) for field, part in ADDRESS_PARTS.items()}
    if line.name == "TEL":
        return _line_text(line).removeprefix("tel:")
    return _line_text(line)


def _note(card) -> str:
    texts = (_text(z.value).replace("\r\n", "\n") for z in card.contents.get("note", []))
    return "\n".join(text for text in texts if text)


def _organization(card) -> tuple[str, str]:
    """Company and department. Whatever comes after the first department belongs to it."""
    value = getattr(getattr(card, "org", None), "value", "")
    company, *units = value if isinstance(value, list) else [value]
    return _text(company), _text(units)


def _circles(card) -> list[str]:
    """The categories of the vCard, each one once."""
    values = (
        z.value if isinstance(z.value, list) else [z.value] for z in card.contents.get("categories", [])
    )
    return list(dict.fromkeys(name for items in values for w in items if (name := _text(w))))


def _contact_method(card, line) -> dict:
    value, label = _value(line), _label(card, line)
    if line.name == "IMPP":
        scheme, _, rest = value.partition(":")
        value = unquote(rest or value)
        # The phone keeps only the scheme, and its type "Home" says nothing about the service.
        custom = label if _label_line(card, line) else ""
        service = SERVICES.get(scheme.lower()) or scheme.capitalize()
        label = next(iter(line.params.get("X-SERVICE-TYPE", [])), "") or custom or service
    return {"value": value, "label": label}


def as_dict(card) -> dict:
    def values_of(prop):
        return [(_value(z), _label(card, z)) for z in card.contents.get(prop, [])]

    name = getattr(card, "n", None)
    result = {"uid": card.uid.value, "name": display_name(card)}
    result |= {field: _text(getattr(name.value, part)) if name else "" for field, part in NAME_PARTS.items()}
    for field, prop in SIMPLE.items():
        line = getattr(card, prop, None)
        result[field] = _line_text(line) if line else ""
    result |= zip(ORGANIZATION, _organization(card), strict=True)
    result["birthday"] = birthday(card) or ""
    result["note"] = _note(card)
    result["circles"] = _circles(card)
    methods = card.contents.get("url", []) + card.contents.get("impp", [])
    result["contact_methods"] = [method for z in methods if (method := _contact_method(card, z))["value"]]
    result["phones"] = [{"value": w, "label": label} for w, label in values_of("tel")]
    result["emails"] = [{"value": w, "label": label} for w, label in values_of("email")]
    result["addresses"] = [{**w, "label": label} for w, label in values_of("adr")]
    result["photo"] = bool(photo(card))
    return result


def other_details(card) -> list:
    """What the app doesn't show, in the same order and spelling for the same content."""
    return sorted(
        (
            z.name.upper(),
            str(z.value),
            sorted((k.upper(), sorted(w.upper() for w in v)) for k, v in z.params.items()),
        )
        for z in card.getChildren()
        if z.name.lower() not in KNOWN
    )


def as_dict_safe(text: str, uid: str) -> dict:
    """Like as_dict. An unreadable card is logged and doesn't take the others down with it."""
    try:
        return as_dict(parse(text))
    except Exception:
        log.exception("The contact %s is unreadable", uid)
        card = vobject.vCard()
        card.add("uid").value = uid
        card.add("fn").value = t(UNREADABLE)
        return as_dict(card)


def photo(card) -> bytes | None:
    """Embedded images only. References to other servers are not loaded."""
    if photo_is_gone(card):
        return None
    value = photo_value(card)
    if isinstance(value, str) and (data := re.match(r"data:[^,]*;base64,", value)):
        try:
            return b64decode(value[data.end() :])
        except ValueError:
            return None
    return value if isinstance(value, bytes) else None


def image_type(image: bytes) -> str | None:
    """Recognised by the content, not by what the vCard claims."""
    return next((media_type for prefix, media_type in IMAGE_TYPES.items() if image.startswith(prefix)), None)


# --- Changing -------------------------------------------------------------


def apply(text: str | None, fields: dict) -> str:
    """Sets only the given fields. Lists replace the previous content of the field."""
    fields = dict(fields)
    if text is None:
        card = vobject.vCard()
        card.add("uid").value = fields.pop("uid")
        card.add("n").value = Name()
        card.add("fn").value = ""
    else:
        card = parse(text)
    if unknown := fields.keys() - FIELDS:
        raise InvalidInput(t("Unknown fields: {fields}", fields=", ".join(sorted(unknown))))

    company, department = _organization(card)
    company_names = {company, " / ".join(filter(None, (company, department)))}  # the second is from DAVx5
    for field in SIMPLE.keys() - {*ORGANIZATION} & fields.keys():
        _set(card, SIMPLE[field], check(field, fields[field]))
    if {*ORGANIZATION} & fields.keys():
        _set_organization(card, {f: check(f, fields[f]) for f in ORGANIZATION if f in fields})
    if "note" in fields and (note := check("note", fields["note"], multiline=True)) != _note(card):
        card.contents.pop("note", None)
        if note:
            card.add("note").value = note
    if "contact_methods" in fields:
        _set_contact_methods(card, fields["contact_methods"])
    if "circles" in fields:
        _set_circles(card, fields["circles"])
    if "birthday" in fields:
        _set_birthday(card, check_birthday(fields["birthday"]))
    for field in LISTS.keys() & fields.keys():
        _set_list(card, field, fields[field])
    if {*NAME_PARTS, *ORGANIZATION} & fields.keys():
        _set_name(card, {f: check(f, fields[f]) for f in NAME_PARTS.keys() & fields.keys()}, company_names)
    return card.serialize()


def photo_value(card):
    """The photo line's value as it is, also an address or the marker for a photo that isn't kept."""
    return getattr(getattr(card, "photo", None), "value", None)


def photo_is_gone(card) -> bool:
    """The history had a photo here and didn't keep it."""
    value = photo_value(card)
    if isinstance(value, str):
        return value.startswith(b64encode(GONE).decode()[:6])
    return isinstance(value, bytes) and value.startswith(GONE)


def keep_photo(text: str, current: str | None) -> str:
    """`text` with the photo that `current` has. The history doesn't keep old photos, so bringing back a
    card must not bring back a photo, nor take the current one away. Without `current`, only the marker
    for a photo that is gone is left out."""
    card, now = parse(text), parse(current) if current else None
    if now is None:
        if not photo_is_gone(card):
            return text
    elif photo_value(card) == photo_value(now):
        return text
    card.contents.pop("photo", None)
    if now is not None and "photo" in now.contents:
        card.contents["photo"] = now.contents["photo"]
    return card.serialize()


def set_photo(text: str, image: bytes | None) -> str:
    """`image` is a JPEG, None removes the photo."""
    card = parse(text)
    card.contents.pop("photo", None)
    if image and _is_version_4(card):
        line = card.add("photo")
        line.value, line.encoded = "data:image/jpeg;base64," + b64encode(image).decode(), True
    elif image:
        line = card.add("photo")
        line.value = image
        line.encoding_param = "b"
        line.type_param = "JPEG"
    return card.serialize()


# --- Merging --------------------------------------------------------------

# What `merge` and the fields deal with. Everything else is kept as it is.
KNOWN = {
    *("version", "uid", "prodid", "rev", "fn", "n", "sort-string", "bday", "note", "photo", "categories"),
    *("x-ablabel", "url", "impp", *SIMPLE.values(), *LISTS.values()),
}
# A card can have only one of these. With any other unknown field, both stay.
ONLY_ONE = re.compile(
    "tz|geo|class|mailer|kind|gender|(x-)?anniversary|x-(gender|spouse|manager|assistant|phonetic-.*|.*file-as)"
)


def merge(text: str, other_text: str, taken: set[str]) -> tuple[str, list[str]]:
    """The first card with everything the other one has in addition, and in words what is dropped.

    Values of which there is only one are set with `apply`. But for the fields in `taken` the line of
    the other card replaces the own one, because it can contain more than the app shows."""
    card, other = parse(text), parse(other_text)
    notes: list[str] = []
    _rename_groups(card, other)
    whole = {*ORGANIZATION} if {*ORGANIZATION} <= taken else set()
    for field in (SIMPLE.keys() - {*ORGANIZATION} | {"photo"} | whole) & taken:
        prop = SIMPLE.get(field, field)
        card.contents.pop(prop, None)
        for line in other.contents.get(prop, []):
            _adopt(card, other, line)
    for prop in (*LISTS.values(), "url", "impp"):
        for line in other.contents.get(prop, []):
            _add_to_list(card, other, line, notes)
    _set_circles(card, _circles(card) + _circles(other))
    _merge_name(card, other, notes)
    for prop, lines in other.contents.items():
        unreadable = prop == "bday" and birthday(other) is None
        for line in lines if unreadable or prop not in KNOWN else []:
            value, existing = _line_text(line), card.contents.get(prop, [])
            known = ((_line_text(z), _label(card, z)) for z in existing)
            if not value or (value, _label(other, line)) in known:
                continue
            if unreadable or (existing and ONLY_ONE.fullmatch(prop)):
                notes.append(t("The detail {name} is dropped: {value}", name=prop.upper(), value=value))
            else:
                _adopt(card, other, line)
    return card.serialize(), notes


def as_stored(text: str) -> str:
    """With the line breaks of a card in its file. Inside XML they arrive differently."""
    return re.sub(r"\r?\n", "\r\n", text)


def same_card(a: str | None, b: str | None, *, gone_photo_matches: bool = False) -> bool:
    """Whether two texts are the same card, no matter how the lines are folded. With `gone_photo_matches`,
    a photo the history didn't keep matches any photo."""
    if a == b or not (a and b):
        return a == b
    cards = parse(a), parse(b)
    if gone_photo_matches and any(map(photo_is_gone, cards)):
        for card in cards:
            card.contents.pop("photo", None)
    return cards[0].serialize() == cards[1].serialize()


def own_name(text: str) -> str:
    """The displayed name if it isn't simply made from its parts or the company, for example "Mum"."""
    card = parse(text)
    name = display_name(card)
    derived = (_full_name(card), as_dict(card)["company"], t(NO_NAME))
    return "" if any(_name_words(name) == _name_words(d) for d in derived) else name


def _name_words(name: str) -> list[str]:
    return sorted(re.findall(r"\w+", name.casefold()))


def _rename_groups(card, other) -> None:
    """`item1` connects a line with its label. The same name means something else in another card."""
    taken = {(z.group or "").lower() for c in (card, other) for lines in c.contents.values() for z in lines}
    free = (g for n in range(1, 100_000) if (g := f"item{n}") not in taken)
    new: dict[str, str] = {}
    for line in (z for lines in other.contents.values() for z in lines if z.group):
        line.group = new.get(line.group.lower()) or new.setdefault(line.group.lower(), next(free))


def _adopt(card, other, line) -> None:
    """Moves a line from another card, together with its label."""
    card.contents.setdefault(line.name.lower(), []).append(line)
    label = _label_line(other, line)
    # Two labels with the same text count as equal, but each belongs to a line of its own.
    if label is not None and not any(z is label for z in card.contents.get("x-ablabel", [])):
        card.contents.setdefault("x-ablabel", []).append(label)


def _add_to_list(card, other, line, notes: list[str]) -> None:
    def key(z):
        value = _value(z)
        if z.name == "ADR":
            return tuple(w.casefold() for w in value.values())
        return (z.name == "TEL" and number(value)) or value.casefold().rstrip("/")

    prop, value = line.name.lower(), _value(line)
    if not (any(value.values()) if prop == "adr" else value):
        return
    same = next((z for z in card.contents.get(prop, []) if key(z) == key(line)), None)
    if same is None:
        _adopt(card, other, line)
    elif label := _label(other, line):
        if not _label(card, same):
            _set_label(card, same, label)
        elif not _has_label(card, same, label):
            field = next((f for f, p in LISTS.items() if p == prop), "contact_methods")
            shown = ", ".join(filter(None, value.values())) if prop == "adr" else _value(same)
            notes.append(
                t(
                    "{field}, {value}: the label “{label}” is dropped",
                    field=t(FIELD_LABELS[field]),
                    value=shown.replace("\n", ", "),
                    label=label,
                )
            )


def _merge_name(card, other, notes: list[str]) -> None:
    """First and last names are chosen. This is about titles like "Dr." and names without parts."""
    if _is_nameless(_display_name(card)) and not _is_nameless(_display_name(other)):
        (getattr(card, "fn", None) or card.add("fn")).value = _display_name(other)
    theirs = getattr(getattr(other, "n", None), "value", None)
    if not hasattr(card, "n"):
        card.add("n").value = Name()
    made_from_parts = _full_name(card) == _display_name(card)
    for part in ("prefix", "suffix"):
        ours, new = _text(getattr(card.n.value, part)), _text(getattr(theirs, part, ""))
        if new and not ours:
            setattr(card.n.value, part, new)
        elif new and new != ours:
            notes.append(t("The name “{name}” is dropped", name=new))
    if made_from_parts and hasattr(card, "fn"):
        card.fn.value = _full_name(card)


def check(field: str, value, multiline: bool = False) -> str:
    """`field` is for the message: the name of a field or its label."""
    name = t(FIELD_LABELS.get(field, field))
    value = str(value or "").replace("\r\n", "\n").strip()
    if multiline:
        if FORBIDDEN_CHARS.search(value):
            raise InvalidInput(t("{field}: control characters aren’t allowed.", field=name))
    elif FORBIDDEN_CHARS.search(value) or any(ord(z) < 32 or ord(z) == 127 for z in value):
        raise InvalidInput(t("{field}: line breaks and control characters aren’t allowed.", field=name))
    return value


def check_birthday(value) -> str:
    """As precise as known: `YYYY-MM-DD`, `--MM-DD`, `YYYY-MM`, `YYYY` or `~YYYY` for an estimate."""
    value = check("birthday", value)
    # 2000 is a leap year, so 29 February without a year is valid too.
    day = "2000" + value[1:] if value.startswith("--") else value.removeprefix("~")
    if value:
        try:
            if not re.fullmatch(r"~?\d{4}|\d{4}-\d\d(-\d\d)?|--\d\d-\d\d", value, re.ASCII):
                raise ValueError
            if date.fromisoformat(day + "-01-01"[: 10 - len(day)]).year not in YEARS:
                raise ValueError
        except ValueError:
            raise InvalidInput(
                t(
                    "Birthday: use YYYY-MM-DD, or --MM-DD without a year."
                    " If less is known, use YYYY-MM, YYYY or ~YYYY for an estimate."
                )
            ) from None
    return value


def _set(card, prop: str, value: str) -> None:
    line = getattr(card, prop, None)
    if (_line_text(line) if line else "") == value:
        return
    if not value:
        _remove_first(card, prop)
        return
    line = line or card.add(prop)
    line.value, line.encoded = value, False


def _remove_first(card, prop: str) -> None:
    """The line that is shown. Nobody has seen the others, so nobody wanted to remove them."""
    line, *others = card.contents.pop(prop)
    _remove_label(card, line)
    if others:
        card.contents[prop] = others


def _set_organization(card, new: dict) -> None:
    before = dict(zip(ORGANIZATION, _organization(card), strict=True))
    after = before | new
    if after == before:
        return
    if not any(after.values()):
        _remove_first(card, "org")
        return
    line = getattr(card, "org", None) or card.add("org")
    units = line.value[1:] if isinstance(line.value, list) else []
    if after["department"] != before["department"]:
        units = [after["department"]] if after["department"] else []
    line.value = [after["company"], *units]


def _set_name(card, parts: dict, company_names: set[str]) -> None:
    """`company_names` is how the contact was displayed if that was only its company."""
    before = as_dict(card)
    after = {f: parts.get(f, before[f]) for f in NAME_PARTS}
    changed = {before[f]: after[f] for f in NAME_PARTS if after[f] != before[f]}
    is_company = before["name"] in company_names
    if not changed and not is_company and before["name"] != t(NO_NAME):
        return
    if not any(after.values()) and not before["company"]:
        raise InvalidInput(t("A contact needs a name or a company."))
    if not hasattr(card, "n"):
        card.add("n").value = Name()
    old_name = _full_name(card)
    for field, part in NAME_PARTS.items():
        if after[field] != before[field]:
            setattr(card.n.value, part, after[field])
    card.contents.pop("sort-string", None)  # eM Client creates it again
    if is_company and before["company"] and (old_name or not any(after.values())):
        display = before["company"]
    else:
        display = _renamed(before["name"], old_name, changed) or _full_name(card) or before["company"]
    (getattr(card, "fn", None) or card.add("fn")).value = display


def _renamed(display: str, old_name: str, changed: dict[str, str]) -> str:
    """The displayed name with its changed parts if the device has its own way to write it, like
    "Muster, Anna", or "Mum", where nothing changes. Otherwise nothing."""
    if not old_name or display == old_name:
        return ""
    if not {*_name_words(display)} & {*_name_words(old_name)}:
        return display
    parts = re.compile(rf"(?<!\w)({'|'.join(map(re.escape, changed))})(?!\w)")
    if not all((*changed, *changed.values())) or {*parts.findall(display)} != changed.keys():
        return ""  # nobody knows where it belongs
    return parts.sub(lambda found: changed[found[1]], display)


def _has_method_label(card, line, label: str) -> bool:
    shown = _contact_method(card, line)["label"]
    # Only if the label of the line is what is shown can it be meant in another language.
    return shown == label or (shown == _label(card, line) and _has_label(card, line, label))


def _has_method_value(card, line, value: str) -> bool:
    return _contact_method(card, line)["value"] == value


def _web_address(value: str) -> str:
    if re.fullmatch(r"[^\s@:/]+\.[a-zA-Z]{2,}(/\S*)?", value):
        value = "https://" + value
    return value if re.match(r"https?://\S+$", value) else ""


def _set_contact_methods(card, methods) -> None:
    """Web addresses become URL, everything else becomes IMPP with the name of the service."""
    remaining = card.contents.pop("url", []) + card.contents.pop("impp", [])
    items = [_checked("contact_methods", item) for item in methods]

    def same_label_and_kind(z, value, label):
        return _has_method_label(card, z, label) and (z.name == "URL") == bool(_web_address(value))

    lines = _matching(
        remaining,
        items,
        lambda z, value, label: _has_method_value(card, z, value) and _has_method_label(card, z, label),
        lambda z, value, label: z.name == "URL" and _has_method_value(card, z, value),
        same_label_and_kind,
    )
    for (value, label), line in zip(items, lines, strict=True):
        url = _web_address(value)
        if line is not None:
            card.contents.setdefault(line.name.lower(), []).append(line)
        elif url:
            line = card.add("url")
        elif re.fullmatch(r"[^\";:,]+", label):
            line = card.add("impp")
            line.value = (re.sub("^[^a-z]+|[^a-z0-9]", "", label.lower()) or "x") + ":"
            line.params["X-SERVICE-TYPE"] = [label]
        else:
            raise InvalidInput(
                t("Contact methods: put the name of the service under “Type”, for example Signal.")
            )
        if not _has_method_value(card, line, value):
            # For phones it has to be an address, so without spaces.
            service = line.value.partition(":")[0]
            line.value = url or f"{service}:{quote(value, safe=IN_ADDRESSES)}"
            line.encoded = True  # is written unchanged
        if not _has_method_label(card, line, label):
            _set_label(card, line, label)
    for line in remaining:
        _remove_label(card, line)


def _set_circles(card, circles) -> None:
    new = list(dict.fromkeys(k for k in (check("circles", k) for k in circles) if k))
    if new == _circles(card):
        return
    card.contents.pop("categories", None)
    if new:
        card.add("categories").value = new


def _set_birthday(card, value: str) -> None:
    if value == (birthday(card) or ""):
        return
    if value and not has_day(value):
        raise InvalidInput(t("Devices only understand a birthday with day and month."))
    card.contents.pop("bday", None)
    if not value:
        return
    line = card.add("bday")
    if _is_version_4(card):
        line.value = "--" * value.startswith("--") + value.replace("-", "")
    elif value.startswith("--"):
        line.value = f"1604-{value[2:]}"
        line.params["X-APPLE-OMIT-YEAR"] = ["1604"]
    else:
        line.value = value


def _set_address(line, value: dict) -> None:
    before = _value(line)
    for field in (f for f in ADDRESS_PARTS if value[f] != before[f]):
        setattr(line.value, ADDRESS_PARTS[field], value[field])
        line.params.pop("LABEL", None)  # the whole old address as text


def _matching(remaining: list, items: list, *tests) -> list:
    """The line of each item, or None. A test is only used for what the ones before didn't find.

    What was found is no longer in `remaining`."""
    found = [None] * len(items)
    for test in tests:
        for n, item in enumerate(items):
            if found[n] is None:
                at = next((i for i, z in enumerate(remaining) if test(z, *item)), None)
                found[n] = None if at is None else remaining.pop(at)
    return found


def _set_list(card, field: str, items) -> None:
    prop = LISTS[field]
    remaining = list(card.contents.get(prop, []))
    items = [_checked(field, item) for item in items]
    lines = _matching(
        remaining,
        items,
        lambda z, value, label: _value(z) == value and _has_label(card, z, label),
        lambda z, value, label: _value(z) == value,
        # Probably a changed value: its line knows things that only the device shows.
        lambda z, value, label: _has_label(card, z, label),
    )
    new = []
    for (value, label), line in zip(items, lines, strict=True):
        if line is None:
            line = card.add(prop)
            line.value = Address() if prop == "adr" else value
        if prop == "adr":
            _set_address(line, value)
        elif _value(line) != value:
            line.value = value
            line.params.pop("VALUE", None)  # no longer an address like tel:+49…
        if not _has_label(card, line, label):
            _set_label(card, line, label)
        new.append(line)
    for line in remaining:
        _remove_label(card, line)
    if new:
        card.contents[prop] = new
    else:
        card.contents.pop(prop, None)


def _checked(field: str, item: dict):
    allowed = {"label", *(ADDRESS_PARTS if field == "addresses" else ("value",))}
    if not isinstance(item, dict) or item.keys() - allowed:
        raise InvalidInput(
            t(
                "{field}: only {fields} are allowed.",
                field=t(FIELD_LABELS[field]),
                fields=", ".join(sorted(allowed)),
            )
        )
    parts = {k: check(field, item.get(k), k == "street") for k in allowed}
    label = parts.pop("label")
    if not any(parts.values()):
        raise InvalidInput(t("{field}: one entry is empty.", field=t(FIELD_LABELS[field])))
    return ({f: parts[f] for f in ADDRESS_PARTS} if field == "addresses" else parts["value"]), label


def _remove_label(card, line) -> None:
    custom = _label_line(card, line)
    if custom is not None:
        card.contents["x-ablabel"] = [z for z in card.contents["x-ablabel"] if z is not custom]
        if not card.contents["x-ablabel"]:
            del card.contents["x-ablabel"]


def _set_label(card, line, label: str) -> None:
    _remove_label(card, line)
    rest = [w for w in _types(line) if w.lower() not in TYPE_TO_LABEL]
    line.singletonparams = []
    if label in LABEL_TO_TYPE:
        rest.append(LABEL_TO_TYPE[label])
    elif label:
        if not line.group:
            taken = {(z.group or "").lower() for lines in card.contents.values() for z in lines}
            line.group = next(g for n in range(1, 10_000) if (g := f"item{n}") not in taken)
        custom = card.add("x-ablabel")
        custom.group, custom.value = line.group, label
    if rest:
        line.params["TYPE"] = rest
    else:
        line.params.pop("TYPE", None)
