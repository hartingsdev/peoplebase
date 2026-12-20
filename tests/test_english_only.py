"""The repository is in English. This test fails when German slips back in, in file names too."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent

# The only places where German belongs.
GERMAN_PLACES = (
    "docs/drafts/a.html",
    "docs/drafts/b.html",
    "docs/drafts/c.html",
    "docs/drafts/basis.css",
    "docs/drafts/daten.js",
    "docs/drafts/bilder/",
    "src/peoplebase/locales/de.json",
    "tests/test_i18n.py",  # checks German output and German input
    "tests/test_english_only.py",
)
# Made-up names with special letters, they check sorting, initials and encoding. And one German date as input.
ALLOWED = {"änne", "än", "äm", "özlem", "krüger", "ü", "ßa"}

WORDS = set(
    """
    aber alle allein als alte alten andere anderer anderes antwort anzahl auch auf aus ausgabe bei beide
    beim bekannt benutzer bereich bestehend bezeichnung bild bilder bis bisher bitte breite buch damit
    danach dann das dass datei dateien daten datum dazu dein deine dem den denn der des deshalb diese
    dieser dieses doch dort drei druck durch eigene eigenes ein eine einem einen einer eines einfach
    eingabe eins entfernen er ergebnis erst erste ersten erster essen etwas familie farbe fehler fehlt
    feld felder fertig firma frage freund freunde funktion ganz gegen gelesen gemerkt genau gesamt
    geschenk geschlecht gibt gleich gross grosse grund gruppe gruppen haben heute hier hinweis hoehe ich
    ihr immer inhalt ist jahr jede jeder jedes jetzt kann karte karten kein keine keinen klein knopf
    knoten kopf kreis kreise kurz leer lesen letzte leute linie linien liste loeschen machen marke mehr
    meldung mensch menschen mit mitte monat muss nach nachname neben neu neue neuen neuer nicht nichts
    noch notiz nummer nur nutzer oben oder offen ohne ordner ort orte paar paare passwort pfad platz
    pruefen quelle rand regel reihe richtung satz schluessel schon schreiben schritt sehr seit seite
    seiten sich sie sind sitzung sofort soll sonst speichern sprache stelle strasse suche suchen symbole
    tage teil teile telefon termin titel treffer ueber uhr umgebung unbekannt und unten verbunden verlauf
    viele vom von vor vorhanden vorher vorname vorschau waehlen wann warum weg weil weiter weitere
    weiteres wenn wer werden wert werte wie wieder wird wo woher wort worte zahl zeichen zeigen zeile
    zeilen zeit ziel zu zugang zum zur zurueck zusatz zustand zwei zwischen
    """.split()
)
# Anywhere inside a word. None of these occur in English words.
PARTS = tuple(
    """
    abgleich abmeld adresse aender anlegen anmeld ansicht anzeig auswahl bearbeit beziehung einstell
    eintra eintraeg ergaenz erlaubt formular geburt gefunden geloescht geraet geschuetzt geschwister
    kalender kennung koennen kontakt loesch moeglich nachricht netz oeffn rueck schaltflaeche schluess
    schrift schutz spalte statisch strasse tabelle ueber umfeld verbind verstorb verwalt vorlage waehl
    werkzeug wiederherst zeichn zugaeng
    """.split()
)


def files() -> list[str]:
    """Everything that is tracked or would be tracked."""
    command = ["git", "ls-files", "--cached", "--others", "--exclude-standard"]
    names = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    return [n for n in names if (ROOT / n).is_file() and not n.startswith(GERMAN_PLACES) and n != "uv.lock"]


def german(text: str) -> set[str]:
    """German words in a text, also as parts of identifiers such as `neueWerte` or `neue_werte`."""
    found = set()
    for word in re.findall(r"[^\W\d_]+", re.sub(r"(?<=[a-zß-ü])(?=[A-ZÄÖÜ])", " ", text)):
        low = word.lower()
        if low in WORDS or re.search("[äöüß]", low) or any(p in low for p in PARTS):
            found.add(low)
    return found - ALLOWED


def test_the_search_finds_german():
    samples = (
        "neueWerte",
        "def kontakt_anlegen",
        "# Wer es war",
        "--auf-knopf",
        "Müller",
        "größe",
        "id=netzliste",
    )
    assert [s for s in samples if not german(s)] == []
    assert german("The values of a contact, kind, data-field, newest_first, Änne") == set()


def test_there_is_something_to_search():
    names = files()
    assert len(names) > 50 and "src/peoplebase/web.py" in names and "README.md" in names


@pytest.mark.parametrize("name", files())
def test_no_german(name):
    assert german(name) == set(), "file name"
    raw = (ROOT / name).read_bytes()
    if b"\0" in raw:
        return  # fonts and images
    lines = enumerate(raw.decode().splitlines(), 1)
    assert {number: words for number, line in lines if (words := german(line))} == {}
