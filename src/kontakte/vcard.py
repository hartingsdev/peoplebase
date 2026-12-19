"""Lesen und Ändern von vCards. Was hier niemand kennt, bleibt unangetastet."""

import re

import vobject


def lesen(text: str):
    return vobject.readOne(text)


def geburtstag(karte) -> str | None:
    """`JJJJ-MM-TT`, ohne bekanntes Jahr `--MM-TT`. Unlesbares ergibt None."""
    zeile = getattr(karte, "bday", None)
    if zeile is None:
        return None
    treffer = re.match(r"(\d{4}|--)-?(\d{2})-?(\d{2})(?:T.*)?$", str(zeile.value).strip())
    if not treffer:
        return None
    jahr, monat, tag = treffer.groups()
    # Apple schreibt 1604 und einen eigenen Parameter, wenn das Jahr fehlt.
    if jahr == "1604" or jahr in zeile.params.get("X-APPLE-OMIT-YEAR", []):
        jahr = "--"
    if not (1 <= int(monat) <= 12 and 1 <= int(tag) <= 31):
        return None
    return f"--{monat}-{tag}" if jahr == "--" else f"{jahr}-{monat}-{tag}"


def anzeigename(karte) -> str:
    name = getattr(karte, "fn", None)
    return (name.value.strip() if name else "") or "Ohne Namen"
