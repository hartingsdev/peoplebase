"""Translates between a contact and the edit form."""

import re
from datetime import date
from itertools import zip_longest
from urllib.parse import urlsplit

from .dates import MONTHS, format_date
from .entries import KINDS
from .i18n import in_all_languages, q, t
from .vcard import YEARS, InvalidInput

TEXT_FIELDS = (
    "first_name",
    "middle_name",
    "last_name",
    "nickname",
    "company",
    "department",
    "job",
    "how_met",
    "met_place",
    "met_through",
    "food",
    "note",
    "gender",
)
DATE_FIELDS = ("met_on", "death_date")
MULTILINE = {"how_met", "food", "note", "street"}
BIRTHDAY = ("day", "month", "year", "estimated")
# The website of the company is one of the contact methods. The form shows it next to the company and
# remembers its label and place, so that saving without a change changes nothing.
WORK_URL = ("work_url", "work_url_label", "work_url_position")
ADDRESS_FIELDS = ("street", "extra", "po_box", "postal_code", "city", "region", "country", "label")


def from_contact(k: dict) -> dict:
    """The values the form starts with."""
    known = re.fullmatch(r"~?(\d{4}|-)?(?:-(\d\d))?(?:-(\d\d))?", k["birthday"])
    year, month, day = known.groups("")
    methods = list(k["contact_methods"])
    work = next((n for n, m in enumerate(methods) if _is_work_url(m)), None)
    url = methods.pop(work) if work is not None else {"value": "", "label": ""}
    return {
        **dict(zip(WORK_URL, (url["value"], url["label"], "" if work is None else str(work)), strict=True)),
        **{f: k[f] for f in TEXT_FIELDS},
        "met_on": format_date(k["met_on"]),
        "death_date": format_date(k["death_date"]) if k["deceased"] else "",  # not shown otherwise
        "day": day.lstrip("0"),
        "month": month.lstrip("0"),
        "year": year.strip("-"),
        "estimated": k["birthday"].startswith("~"),
        "deceased": k["deceased"],
        "death_yearly": k["death_yearly"],
        "phones": k["phones"],
        "emails": k["emails"],
        "addresses": k["addresses"],
        "circles": k["circles"],
        "contact_methods": methods,
    }


def _is_work_url(method: dict) -> bool:
    return method["value"].startswith(("https://", "http://")) and method["label"] in in_all_languages("Work")


EMPTY = from_contact(
    {
        **dict.fromkeys((*TEXT_FIELDS, *DATE_FIELDS), ""),
        "birthday": "",
        "deceased": False,
        "death_yearly": False,
    }
    | {"phones": [], "emails": [], "addresses": [], "circles": [], "contact_methods": []}
)


def from_form(f) -> dict:
    """The input as it is, so that it can be shown again unchanged after an error."""

    def rows(prefix: str, parts: tuple, names: dict | None = None) -> list[dict]:
        """`names` are the form fields that aren't called like the part."""
        columns = [
            [w.strip() for w in f.getlist((names or {}).get(part, f"{prefix}_{part}"))] for part in parts
        ]
        all_rows = [dict(zip(parts, values, strict=True)) for values in zip_longest(*columns, fillvalue="")]
        # A label alone is not an entry.
        return [z for z in all_rows if any(w for part, w in z.items() if part != "label")]

    addresses = rows("address", ADDRESS_FIELDS)
    for a in addresses:
        a["street"] = a["street"].replace("\r\n", "\n")
    return {
        **{
            x: f.get(x, "").replace("\r\n", "\n").strip()
            for x in (*TEXT_FIELDS, *DATE_FIELDS, *WORK_URL, "day", "month", "year")
        },
        "estimated": f.get("estimated") == "yes",
        # The form only shows the date of death if this is ticked.
        **({"deceased": True} if f.get("deceased") == "yes" else {"deceased": False, "death_date": ""}),
        "death_yearly": f.get("deceased") == "yes" and f.get("death_yearly") == "yes",
        "phones": rows("phone", ("value", "label")),
        # Password managers take a field with "email" in its name for a login.
        "emails": rows("email", ("value", "label"), {"label": "inbox_type"}),
        "addresses": addresses,
        "contact_methods": rows("contact_method", ("value", "label")),
        "circles": [w for w in (*f.getlist("circles"), f.get("new_circle", "").strip()) if w],
    }


def fields(entered: dict, stored_url: str = "") -> dict:
    """The input as fields for the service. `stored_url` is the website of the company so far, it may be
    something the form wouldn't accept."""
    rest = {f: w for f, w in entered.items() if f not in (*BIRTHDAY, *WORK_URL)}
    if entered["work_url"]:
        url = entered["work_url"] if entered["work_url"] == stored_url else _web_address(entered["work_url"])
        position = entered["work_url_position"]
        methods = list(entered["contact_methods"])
        at = int(position) if position.isdecimal() else len(methods)
        methods.insert(at, {"value": url, "label": entered["work_url_label"] or t("Work")})
        rest["contact_methods"] = methods
    return {**rest, "birthday": _birthday(*(entered[f] for f in BIRTHDAY))}


def changes(entered: dict, k: dict) -> dict:
    """Only the fields that differ from what the form for `k` shows.

    Not everything survives the way through a form: the order of the circles, empty values, line breaks
    in a field with a single line. Whoever didn't change such a field must not change the contact."""
    shown = from_contact(k)
    new, old = fields(entered, shown["work_url"]), fields(shown, shown["work_url"])
    changed = {f: w for f, w in new.items() if _as_submitted(f, w) != _as_submitted(f, old[f])}
    if "circles" in changed:  # The ones that stay keep their order, new ones come last.
        chosen = {_as_submitted("circle", c): c for c in new["circles"]}
        kept = [c for c in k["circles"] if chosen.pop(_as_submitted("circle", c), None)]
        changed["circles"] = kept + list(chosen.values())
    return changed


def _as_submitted(field: str, value):
    """What a browser makes of a value, for comparing."""
    if field == "circles":
        return {_as_submitted("circle", c) for c in value}
    if isinstance(value, list):
        rows = [{part: _as_submitted(part, w) for part, w in row.items()} for row in value]
        return [row for row in rows if any(w for part, w in row.items() if part != "label")]
    if isinstance(value, str):
        return re.sub(r"\r\n?|\n", "\n" if field in MULTILINE else "", value).strip()
    return value


def _web_address(text: str) -> str:
    """`firm.example/about us` becomes `https://firm.example/about%20us`."""
    given = re.match(r"(https?)://", text, re.IGNORECASE)
    address = f"{given[1].lower() if given else 'https'}://{text[given.end() if given else 0 :]}"
    try:
        parts = urlsplit(address)
        host, _ = parts.hostname or "", parts.port  # an impossible port is an error
    except ValueError:
        host = ""
    # Without https:// it has to look like a domain, otherwise any word would be an address.
    domain = given or ("@" not in parts.netloc and re.search(r"[^.]\.[^\W\d_][^.]+$", host)) if host else None
    if not domain or re.search(r"\s", parts.netloc):
        raise InvalidInput(
            t(
                "{field}: please enter a web address, for example https://example.org.",
                field=t(q("Website of the company")),
            )
        )
    return re.sub(r"\s", "%20", address)


def entry(f) -> tuple[str, dict, int | None]:
    """Kind, details and ID of an entry from its form."""
    kind, number = f.get("kind", ""), f.get("number", "")
    if kind not in KINDS:
        raise InvalidInput(t("That type of entry doesn’t exist."))
    details = {field: f.get(field, "") for field in KINDS[kind].fields}
    for flag in {"done", "yearly"} & details.keys():
        details[flag] = details[flag] == "yes"
    if "people" in details:
        details["people"] = f.getlist("people")
    return kind, details, int(number) if number else None


def single_value(k: dict, field: str, index: str, value: str) -> dict:
    """A single value that was changed right on the page, as a field for the service."""
    if field in ("how_met", "note", "food", "job", "company", "department", "nickname"):
        return {field: value}
    if field not in ("phones", "emails") or not index.isdecimal() or int(index) > len(k[field]):
        raise InvalidInput(t("That field can’t be changed here."))
    items = [dict(e) for e in k[field]] + [{"value": "", "label": ""}]
    items[int(index)]["value"] = value.strip()
    return {field: [e for e in items if e["value"]]}


def _birthday(day: str, month: str, year: str, estimated: bool) -> str:
    """As precise as entered. `estimated` only counts for a year alone."""
    if not (day or month or year):
        return ""
    numbers = all(part.isdecimal() for part in (day, month) if part)
    if (
        not numbers
        or not (year or day)
        or (day and not month)
        or (month and not 1 <= int(month) <= len(MONTHS))
    ):
        raise InvalidInput(t("Birthday: Enter only the year, month and year, day and month, or all three."))
    if year and not (year.isdecimal() and len(year) == 4 and int(year) in YEARS):
        raise InvalidInput(t("The year of birth needs four digits, between 1800 and today."))
    if not month:
        return f"~{year}" if estimated else year
    if not day:
        return f"{year}-{int(month):02}"
    birthday = f"{year or '-'}-{int(month):02}-{int(day):02}"
    try:
        date(int(year or 2000), int(month), int(day))
    except ValueError:
        raise InvalidInput(t("{date} doesn’t exist.", date=format_date(birthday))) from None
    return birthday
