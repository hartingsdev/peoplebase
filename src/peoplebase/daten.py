"""Datumsangaben, so genau wie bekannt: ein Jahr, ein Monat oder ein Tag.

Gespeichert wird `JJJJ`, `JJJJ-MM` oder `JJJJ-MM-TT`. So sortieren sie sich von selbst richtig.
"""

import re
from datetime import date

from .sprache import q, t, ueberall
from .vcard import JAHRE, Ungueltig

MONATE = (
    *(q("January"), q("February"), q("March"), q("April"), q("May"), q("June")),
    *(q("July"), q("August"), q("September"), q("October"), q("November"), q("December")),
)
# Gelesen werden die Namen aller Sprachen.
_NAMEN = {name.lower(): nummer for nummer, quelle in enumerate(MONATE, 1) for name in ueberall(quelle)}
# Aus Ziffern allein gilt immer Tag vor Monat, nie die amerikanische Reihenfolge.
_FORMEN = (
    r"(?P<j>\d{4})(?:-(?P<m>\d{1,2})(?:-(?P<t>\d{1,2}))?)?",
    r"(?:(?P<t>\d{1,2})[./]\s*)?(?P<m>\d{1,2})[./]\s*(?P<j>\d{4})",
    r"(?:(?P<t>\d{1,2})(?:\.|st|nd|rd|th)?\s*)?(?P<m>[^\W\d_]+)\.?\s+(?P<j>\d{4})",
    r"(?P<m>[^\W\d_]+)\.?\s+(?P<t>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<j>\d{4})",
)


def _monat(angabe: str | None) -> int | None:
    """Eine Zahl, ein Monatsname oder sein eindeutiger Anfang, zum Beispiel `sep`."""
    if not angabe or angabe.isdecimal():
        return int(angabe) if angabe else None
    if angabe in _NAMEN:
        return _NAMEN[angabe]
    moeglich = {nummer for name, nummer in _NAMEN.items() if len(angabe) >= 3 and name.startswith(angabe)}
    if len(moeglich) != 1:
        raise ValueError
    return moeglich.pop()


def als_iso(eingabe) -> str:
    """Liest die üblichen Schreibweisen aller Sprachen, egal welche eingestellt ist. Leer bleibt leer."""
    text = str(eingabe or "").strip().lower()
    if not text:
        return ""
    for form in _FORMEN:
        if not (treffer := re.fullmatch(form, text)):
            continue
        teile = treffer.groupdict()
        try:
            jahr, monat, tag = int(teile["j"]), _monat(teile["m"]), teile["t"] and int(teile["t"])
            date(jahr, monat or 1, tag or 1)
        except ValueError:
            break
        if jahr not in JAHRE:
            break
        return f"{jahr}" + (f"-{monat:02}" if monat else "") + (f"-{tag:02}" if tag else "")
    raise Ungueltig(
        t("“{text}” isn’t a date. You can write 2014, Sep 2014 or 1 Sep 2014, for example.", text=eingabe)
    )


def als_text(iso: str) -> str:
    """`2014-09-01` wird zu `1 September 2014`, `2014-09` zu `September 2014`, `--05-06` zu `6 May`."""
    if iso.startswith("--"):
        return t("{day} {month}", day=int(iso[-2:]), month=t(MONATE[int(iso[2:4]) - 1]))
    jahr, monat, tag = [*iso.split("-"), "", ""][:3]
    if not monat:
        return jahr
    monat = t(MONATE[int(monat) - 1])
    if not tag:
        return t("{month} {year}", month=monat, year=jahr)
    return t("{day} {month} {year}", day=int(tag), month=monat, year=jahr)
