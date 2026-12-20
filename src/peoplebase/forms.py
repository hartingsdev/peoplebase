"""Translates between a contact and the edit form."""

from itertools import zip_longest

from .dates import format_date
from .entries import KINDS
from .i18n import in_all_languages, t
from .vcard import InvalidInput

TEXT_FIELDS = (
    "first_name",
    "middle_name",
    "last_name",
    "nickname",
    "company",
    "job",
    "how_met",
    "met_place",
    "met_through",
    "food",
    "note",
    "gender",
)
DATE_FIELDS = ("met_on", "death_date")
# The website of the company is one of the contact methods. The form shows it next to the company and
# remembers its label and place, so that saving without a change changes nothing.
WORK_URL = ("work_url", "work_url_label", "work_url_position")
ADDRESS_FIELDS = ("street", "extra", "po_box", "postal_code", "city", "region", "country", "label")


def from_contact(k: dict) -> dict:
    """The values the form starts with."""
    year, month, day = "", "", ""
    if k["birthday"]:
        year, month, day = k["birthday"][:-6].strip("-"), k["birthday"][-5:-3], k["birthday"][-2:]
    methods = list(k["contact_methods"])
    work = next((n for n, m in enumerate(methods) if _is_work_url(m)), None)
    url = methods.pop(work) if work is not None else {"value": "", "label": ""}
    return {
        **dict(zip(WORK_URL, (url["value"], url["label"], "" if work is None else str(work)), strict=True)),
        **{f: k[f] for f in TEXT_FIELDS},
        **{f: format_date(k[f]) for f in DATE_FIELDS},
        "day": day.lstrip("0"),
        "month": month.lstrip("0"),
        "year": year,
        "deceased": k["deceased"],
        "phones": k["phones"],
        "emails": k["emails"],
        "addresses": k["addresses"],
        "circles": k["circles"],
        "contact_methods": methods,
    }


def _is_work_url(method: dict) -> bool:
    return method["value"].startswith(("https://", "http://")) and method["label"] in in_all_languages("Work")


EMPTY = from_contact(
    {**dict.fromkeys((*TEXT_FIELDS, *DATE_FIELDS), ""), "birthday": "", "deceased": False}
    | {"phones": [], "emails": [], "addresses": [], "circles": [], "contact_methods": []}
)


def from_form(f) -> dict:
    """The input as it is, so that it can be shown again unchanged after an error."""

    def rows(prefix: str, parts: tuple) -> list[dict]:
        columns = [[w.strip() for w in f.getlist(f"{prefix}_{part}")] for part in parts]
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
        # The form only shows the date of death if this is ticked.
        **({"deceased": True} if f.get("deceased") == "yes" else {"deceased": False, "death_date": ""}),
        "phones": rows("phone", ("value", "label")),
        "emails": rows("email", ("value", "label")),
        "addresses": addresses,
        "contact_methods": rows("contact_method", ("value", "label")),
        "circles": [w for w in (*f.getlist("circles"), f.get("new_circle", "").strip()) if w],
    }


def fields(entered: dict) -> dict:
    """The input as fields for the service."""
    rest = {f: w for f, w in entered.items() if f not in ("day", "month", "year", *WORK_URL)}
    if entered["work_url"]:
        position = entered["work_url_position"]
        methods = list(entered["contact_methods"])
        at = int(position) if position.isdecimal() else len(methods)
        methods.insert(at, {"value": entered["work_url"], "label": entered["work_url_label"] or t("Work")})
        rest["contact_methods"] = methods
    return {**rest, "birthday": _birthday(entered["day"], entered["month"], entered["year"])}


def entry(f) -> tuple[str, dict, int | None]:
    """Kind, details and ID of an entry from its form."""
    kind, number = f.get("kind", ""), f.get("number", "")
    if kind not in KINDS:
        raise InvalidInput(t("That type of entry doesn’t exist."))
    details = {field: f.get(field, "") for field in KINDS[kind].fields}
    if "done" in details:
        details["done"] = details["done"] == "yes"
    if "people" in details:
        details["people"] = f.getlist("people")
    return kind, details, int(number) if number else None


def single_value(k: dict, field: str, index: str, value: str) -> dict:
    """A single value that was changed right on the page, as a field for the service."""
    if field in ("how_met", "note", "food", "job", "company", "nickname"):
        return {field: value}
    if field not in ("phones", "emails") or not index.isdecimal() or int(index) > len(k[field]):
        raise InvalidInput(t("That field can’t be changed here."))
    items = [dict(e) for e in k[field]] + [{"value": "", "label": ""}]
    items[int(index)]["value"] = value.strip()
    return {field: [e for e in items if e["value"]]}


def _birthday(day: str, month: str, year: str) -> str:
    if not (day or month or year):
        return ""
    if not (day.isdecimal() and month.isdecimal()):
        raise InvalidInput(t("A birthday needs a day and a month. The year is optional."))
    if year and not (year.isdecimal() and len(year) == 4):
        raise InvalidInput(t("The year of birth needs four digits. You can also leave it out."))
    return f"{year or '-'}-{int(month):02}-{int(day):02}"
