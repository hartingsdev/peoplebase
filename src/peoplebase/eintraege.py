"""Was es zu einer Person mehrfach geben kann.

Alle Arten liegen in derselben Tabelle und benutzen dieselben Felder. Eine neue Art braucht nur
eine Zeile in ARTEN, Formular, Verlauf, Suche, Export und KI kennen sie dann schon.
"""

from dataclasses import dataclass
from datetime import date

from .daten import als_iso
from .sprache import gross, q, t
from .vcard import Ungueltig, pruefen

LEER = {"titel": "", "datum": "", "wert": "", "text": "", "erledigt": False}


@dataclass(frozen=True)
class Art:
    name: str  # Quelltexte, übersetzt wird bei der Anzeige
    mehrzahl: str
    symbol: str
    felder: dict[str, str]  # Feld -> Beschriftung, das erste ist Pflicht
    neueste_oben: bool = True


ARTEN = {
    "notiz": Art(q("note"), q("Notes"), "notiz", {"text": q("Note"), "datum": q("Date")}),
    "ereignis": Art(
        q("event"),
        q("Events"),
        "fahne",
        {"titel": q("What happened?"), "datum": q("When"), "text": q("More details")},
    ),
    "geschenk": Art(
        q("gift idea"),
        q("Gift ideas"),
        "geschenk",
        {
            "titel": q("Idea"),
            "wert": q("Price"),
            "datum": q("When"),
            "text": q("More details"),
            "erledigt": q("Already given"),
        },
    ),
    "haustier": Art(
        q("pet"),
        q("Pets"),
        "pfote",
        {"titel": q("Name"), "wert": q("Kind of animal"), "text": q("More details")},
        False,
    ),
    "link": Art(q("link"), q("Links"), "kette", {"titel": q("Title"), "wert": q("Address")}, False),
}


def geprueft(art: str, angaben: dict) -> dict:
    """Ein vollständiger Eintrag aus den Angaben, oder eine verständliche Fehlermeldung."""
    if art not in ARTEN:
        raise Ungueltig(t("Unknown type. Choose one of: {types}.", types=", ".join(ARTEN)))
    felder, name = ARTEN[art].felder, gross(t(ARTEN[art].name))
    if fremd := angaben.keys() - felder.keys():
        raise Ungueltig(
            t("{entry}: {fields} can’t be used here.", entry=name, fields=", ".join(sorted(fremd)))
        )
    e = dict(LEER)
    for feld in ("titel", "wert", "text"):
        e[feld] = pruefen(felder.get(feld, feld), angaben.get(feld), mehrzeilig=feld == "text")
    e["datum"] = als_iso(angaben.get("datum"))
    e["erledigt"] = bool(angaben.get("erledigt"))
    pflicht = next(iter(felder))
    if not e[pflicht]:
        raise Ungueltig(t("{entry}: “{field}” is missing.", entry=name, field=t(felder[pflicht])))
    if art == "notiz" and not e["datum"]:
        e["datum"] = date.today().isoformat()
    if art == "link" and not e["wert"].lower().startswith(("https://", "http://")):
        raise Ungueltig(t("Link: the address has to start with https:// or http://."))
    return e


def sortiert(art: str, liste: list[dict]) -> list[dict]:
    liste = sorted(liste, key=lambda e: (e["datum"], e["id"]), reverse=ARTEN[art].neueste_oben)
    return sorted(liste, key=lambda e: e["erledigt"])


def kurz(e: dict) -> str:
    text = e["titel"] or e["text"].split("\n")[0]
    return text if len(text) <= 60 else text[:59] + "…"
