"""Die Sprache der Oberfläche. Es gibt eine für die ganze Installation.

Im Code und in den Vorlagen stehen die englischen Texte. Jede weitere Sprache ist eine Datei in
`sprachen/`, zum Beispiel `de.json`: englischer Text -> Übersetzung. Unter `English` steht dort, wie
die Sprache sich selbst nennt. Was fehlt, erscheint auf Englisch.

Braucht derselbe englische Text zwei Übersetzungen, bekommt er einen Zusatz hinter einem Strich:
`friend|female`. Der Zusatz wird nie angezeigt.
"""

import json
from pathlib import Path

STANDARD = "en"
KATALOGE: dict[str, dict[str, str]] = {STANDARD: {}} | {
    datei.stem: json.loads(datei.read_text(encoding="utf-8"))
    for datei in sorted((Path(__file__).parent / "sprachen").glob("*.json"))
}
_aktuell = STANDARD


def aktuell() -> str:
    return _aktuell


def waehlen(kuerzel: str) -> None:
    """Gilt sofort für alles, was danach angezeigt wird. Gemerkt wird sie im Store."""
    global _aktuell
    _aktuell = kuerzel if kuerzel in KATALOGE else STANDARD


def q(quelle: str) -> str:
    """Kennzeichnet einen Text, der erst bei der Anzeige mit `t` übersetzt wird."""
    return quelle


def in_sprache(kuerzel: str, quelle: str) -> str:
    return KATALOGE[kuerzel].get(quelle) or quelle.partition("|")[0]


def t(quelle: str, **werte) -> str:
    """Der Text in der eingestellten Sprache, mit eingesetzten Werten."""
    text = in_sprache(_aktuell, quelle)
    return text.format(**werte) if werte else text


def mehrzahl(n: int, eins: str, viele: str) -> str:
    return t(eins if n == 1 else viele, n=n)


def ueberall(quelle: str) -> list[str]:
    """Der Text in jeder Sprache, die eingestellte zuerst. Damit wird Gespeichertes wiedererkannt."""
    return list(dict.fromkeys(in_sprache(k, quelle) for k in (_aktuell, *KATALOGE)))


def gross(text: str) -> str:
    """Mit großem Anfang. Im Englischen stehen Bezeichnungen klein, damit sie in Sätze passen."""
    return text[:1].upper() + text[1:]


def namen() -> dict[str, str]:
    """Alle Sprachen, jede mit ihrem eigenen Namen."""
    return {k: in_sprache(k, q("English")) for k in KATALOGE}
