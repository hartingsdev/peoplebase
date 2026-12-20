"""Was es zu einer Person mehrfach geben kann.

Alle Arten liegen in derselben Tabelle und benutzen dieselben Felder. Eine neue Art braucht nur
eine Zeile in ARTEN, Formular, Verlauf, Suche, Export und KI kennen sie dann schon.
"""

from dataclasses import dataclass
from datetime import date

from .daten import als_iso
from .vcard import Ungueltig, pruefen

LEER = {"titel": "", "datum": "", "wert": "", "text": "", "erledigt": False}


@dataclass(frozen=True)
class Art:
    name: str
    mehrzahl: str
    symbol: str
    felder: dict[str, str]  # Feld -> Beschriftung, das erste ist Pflicht
    neueste_oben: bool = True


ARTEN = {
    "notiz": Art("Notiz", "Notizen", "notiz", {"text": "Notiz", "datum": "Datum"}),
    "ereignis": Art(
        "Ereignis",
        "Ereignisse",
        "fahne",
        {"titel": "Was ist passiert?", "datum": "Wann", "text": "Mehr dazu"},
    ),
    "geschenk": Art(
        "Geschenkidee",
        "Geschenkideen",
        "geschenk",
        {
            "titel": "Idee",
            "wert": "Preis",
            "datum": "Wann",
            "text": "Mehr dazu",
            "erledigt": "Schon verschenkt",
        },
    ),
    "haustier": Art(
        "Haustier", "Haustiere", "pfote", {"titel": "Name", "wert": "Tierart", "text": "Mehr dazu"}, False
    ),
    "link": Art("Link", "Links", "kette", {"titel": "Bezeichnung", "wert": "Adresse"}, False),
}


def geprueft(art: str, angaben: dict) -> dict:
    """Ein vollständiger Eintrag aus den Angaben, oder eine verständliche Fehlermeldung."""
    if art not in ARTEN:
        raise Ungueltig(f"Unbekannte Art. Möglich sind: {', '.join(ARTEN)}.")
    felder = ARTEN[art].felder
    if fremd := angaben.keys() - felder.keys():
        raise Ungueltig(f"{ARTEN[art].name}: {', '.join(sorted(fremd))} gibt es hier nicht.")
    e = dict(LEER)
    for feld in ("titel", "wert", "text"):
        e[feld] = pruefen(felder.get(feld, feld), angaben.get(feld), mehrzeilig=feld == "text")
    e["datum"] = als_iso(angaben.get("datum"))
    e["erledigt"] = bool(angaben.get("erledigt"))
    pflicht = next(iter(felder))
    if not e[pflicht]:
        raise Ungueltig(f"{ARTEN[art].name}: „{felder[pflicht]}“ fehlt.")
    if art == "notiz" and not e["datum"]:
        e["datum"] = date.today().isoformat()
    if art == "link" and not e["wert"].lower().startswith(("https://", "http://")):
        raise Ungueltig("Link: Die Adresse muss mit https:// oder http:// beginnen.")
    return e


def sortiert(art: str, liste: list[dict]) -> list[dict]:
    liste = sorted(liste, key=lambda e: (e["datum"], e["id"]), reverse=ARTEN[art].neueste_oben)
    return sorted(liste, key=lambda e: e["erledigt"])


def kurz(e: dict) -> str:
    text = e["titel"] or e["text"].split("\n")[0]
    return text if len(text) <= 60 else text[:59] + "…"
