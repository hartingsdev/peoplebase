"""Startet die Anwendung auf diesem Rechner, mit erfundenen Kontakten und ohne echte Anmeldung.

    uv run python scripts/vorschau.py

Nur zum Ausprobieren: Der Test-Anmeldedienst lässt jeden hinein, deshalb nur über 127.0.0.1.
Die Daten liegen in data/vorschau. Den Ordner löschen heißt: von vorn beginnen.
Mit --beispiele kommen fehlende Beispielpersonen dazu. Mit --sprache en oder de wird die Sprache
umgestellt, sonst bleibt die gespeicherte.
"""

import argparse
import sys
import threading
from datetime import date, timedelta
from pathlib import Path

import uvicorn

WURZEL = Path(__file__).parent.parent
sys.path.insert(0, str(WURZEL / "tests"))

from identity_provider import Anmeldedienst

from peoplebase.app import Einstellungen, anwendung
from peoplebase.dav import Dav
from peoplebase.i18n import KATALOGE
from peoplebase.service import Verwaltung
from peoplebase.store import Store

WER = "Beispiel"


# Vorname, Nachname, Geschlecht, Geburtstag, Beruf, Woher, Kreise
PERSONEN = (
    ("Anna", "Muster", "w", "", "Tischlerin", "Chor in Aachen, seit 2014", ["Familie"]),
    ("Ben", "Muster", "m", "--05-06", "", "Annas Sohn", ["Familie"]),
    ("Cem", "Beispiel", "m", "2000-02-29", "Ingenieur", "Klettern, seit 2018", ["Freunde"]),
    ("Dora", "Test", "w", "", "", "Nachbarin", []),
    ("David", "Okonkwo", "m", "1983-03-03", "Arzt", "Über Anna", ["Familie"]),
    ("Clara", "Muster", "w", "2019-08-17", "", "Annas Tochter", ["Familie"]),
    ("Gisela", "Muster-Brandt", "w", "1957-01-11", "", "Annas Mutter", ["Familie"]),
    ("Jonas", "Brandt", "m", "1988-05-22", "Fotograf", "Annas Bruder", ["Familie"]),
    ("Greta", "Voss", "w", "1984-06-09", "Lehrerin", "Chor in Aachen", ["Freunde", "Chor"]),
    ("Fatima", "Haddad", "w", "1986-12-30", "Architektin", "Studium", ["Freunde"]),
    ("Oskar", "Reuter", "m", "1990-09-14", "", "Brettspielabend", ["Freunde"]),
    ("Marek", "Novák", "m", "", "Teamleiter", "Arbeit, seit 2021", ["Arbeit"]),
    ("Özlem", "Aydın", "w", "1992-11-06", "Entwicklerin", "Arbeit, Team Plattform", ["Arbeit"]),
    ("Lena", "Fischer", "", "", "", "", []),
    ("Tom", "Engel", "", "", "", "", []),
)
# Person, ist, von
BEZIEHUNGEN = (
    ("Ben", "kind", "Anna"),
    ("Clara", "kind", "Anna"),
    ("Ben", "kind", "David"),
    ("Clara", "kind", "David"),
    ("Ben", "geschwister", "Clara"),
    ("David", "verheiratet", "Anna"),
    ("Gisela", "elternteil", "Anna"),
    ("Gisela", "elternteil", "Jonas"),
    ("Jonas", "geschwister", "Anna"),
    ("Cem", "bester_freund", "Anna"),
    ("Greta", "freund", "Anna"),
    ("Oskar", "freund", "Cem"),
    ("Fatima", "freund", "Cem"),
    ("Marek", "vorgesetzt", "Cem"),
    ("Özlem", "kollege", "Cem"),
)


def beispiele(v: Verwaltung) -> None:
    """Legt an, wer noch fehlt. Vorhandene Personen bleiben, wie sie sind."""
    uid = {k["vorname"]: k["uid"] for k in v.liste()}
    for nummer, (vorname, nachname, geschlecht, geburtstag, beruf, woher, kreise) in enumerate(PERSONEN):
        if vorname in uid:
            continue
        bald = date.today() + timedelta(days=9)
        uid[vorname] = v.anlegen(
            {
                "vorname": vorname,
                "nachname": nachname,
                "geschlecht": geschlecht,
                "geburtstag": f"1961-{bald:%m-%d}" if vorname == "Anna" else geburtstag,
                "beruf": beruf,
                "kennengelernt": woher,
                "kreise": kreise,
                "telefone": [{"wert": f"+49 241 55501{nummer:02}", "label": "Mobil"}],
            },
            WER,
        )
    for person, art, von in BEZIEHUNGEN:
        v.beziehung_setzen(uid[person], art, uid[von], WER)


def main() -> None:
    p = argparse.ArgumentParser(description="Vorschau mit erfundenen Kontakten")
    p.add_argument("--beispiele", action="store_true", help="fehlende Beispielpersonen anlegen")
    p.add_argument("--sprache", choices=KATALOGE, help="Vorgabe: die gespeicherte Sprache")
    a = p.parse_args()

    dienst = Anmeldedienst("http://127.0.0.1:8001")
    anmeldung = uvicorn.Server(uvicorn.Config(dienst.app, port=8001, log_level="warning"))
    threading.Thread(target=anmeldung.run, daemon=True).start()

    ordner = WURZEL / "data" / "vorschau"
    store = Store(ordner)
    if a.sprache:
        store.sprache_setzen(a.sprache)  # vor Dav, damit auch der Geburtstagskalender stimmt
    dav = Dav(ordner, store)
    if not store.verlauf() or a.beispiele:
        beispiele(Verwaltung(dav, store))
    e = Einstellungen(
        origin="http://localhost:8000",
        daten=ordner,
        oidc_issuer=dienst.issuer,
        oidc_client_id=dienst.client_id,
        oidc_client_secret=dienst.client_secret,
        oidc_nutzer=dienst.sub,
    )
    print("Vorschau: http://localhost:8000  (beenden mit Strg+C)", flush=True)
    uvicorn.run(anwendung(e, dav, store), port=8000, log_level="warning")


if __name__ == "__main__":
    main()
