"""Datumsangaben, so genau wie bekannt: ein Jahr, ein Monat oder ein Tag.

Gespeichert wird `JJJJ`, `JJJJ-MM` oder `JJJJ-MM-TT`. So sortieren sie sich von selbst richtig.
"""

import re
from datetime import date

from .vcard import JAHRE, Ungueltig

MONATE = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()
_NAMEN = {name.lower(): nummer for nummer, name in enumerate(MONATE, 1)}
_FORMEN = (
    r"(?P<j>\d{4})(?:-(?P<m>\d{1,2})(?:-(?P<t>\d{1,2}))?)?",
    r"(?:(?P<t>\d{1,2})\.\s*)?(?P<m>\d{1,2})[./]\s*(?P<j>\d{4})",
    r"(?:(?P<t>\d{1,2})\.\s*)?(?P<m>[a-zä]+)\s+(?P<j>\d{4})",
)


def als_iso(eingabe) -> str:
    """Liest deutsche und technische Schreibweisen. Leer bleibt leer."""
    text = str(eingabe or "").strip().lower()
    if not text:
        return ""
    for form in _FORMEN:
        if not (treffer := re.fullmatch(form, text)):
            continue
        teile = treffer.groupdict()
        monat = _NAMEN.get(teile["m"], teile["m"])
        try:
            jahr, monat, tag = int(teile["j"]), monat and int(monat), teile["t"] and int(teile["t"])
            date(jahr, monat or 1, tag or 1)
        except ValueError:
            break
        if jahr not in JAHRE:
            break
        return f"{jahr}" + (f"-{monat:02}" if monat else "") + (f"-{tag:02}" if tag else "")
    raise Ungueltig(f"„{eingabe}“ ist kein Datum. Möglich sind zum Beispiel 2014, 9.2014 oder 1.9.2014.")


def als_text(iso: str) -> str:
    """`2014-09-01` wird zu `1. September 2014`, `2014-09` zu `September 2014`."""
    jahr, monat, tag = [*iso.split("-"), "", ""][:3]
    teile = [f"{int(tag)}." if tag else "", MONATE[int(monat) - 1] if monat else "", jahr]
    return " ".join(t for t in teile if t)
