"""Startet die Anwendung auf diesem Rechner, mit erfundenen Kontakten und ohne echte Anmeldung.

    uv run python scripts/vorschau.py

Nur zum Ausprobieren: Der Test-Anmeldedienst lässt jeden hinein, deshalb nur über 127.0.0.1.
Die Daten liegen in data/vorschau. Den Ordner löschen heißt: von vorn beginnen.
"""

import sys
import threading
from datetime import date, timedelta
from pathlib import Path

import uvicorn

WURZEL = Path(__file__).parent.parent
sys.path.insert(0, str(WURZEL / "tests"))

from anmeldedienst import Anmeldedienst

from peoplebase.app import Einstellungen, anwendung
from peoplebase.dav import Dav
from peoplebase.service import Verwaltung
from peoplebase.store import Store

WER = "Beispiel"


def beispiele(v: Verwaltung) -> None:
    bald = date.today() + timedelta(days=9)
    anna = v.anlegen(
        {
            "vorname": "Anna",
            "nachname": "Muster",
            "spitzname": "Anni",
            "beruf": "Tischlerin",
            "firma": "Beispiel GmbH",
            "geburtstag": f"1961-{bald:%m-%d}",
            "telefone": [
                {"wert": "+49 241 5550101", "label": "Mobil"},
                {"wert": "+49 241 5550102", "label": "Ferienhaus"},
            ],
            "emails": [{"wert": "anna@example.org", "label": "Privat"}],
            "adressen": [{"strasse": "Musterweg 12", "plz": "52062", "ort": "Aachen", "label": "Privat"}],
            "kennengelernt": "Chor in Aachen, seit 2014",
            "notiz": "Mag Tee.",
            "geschlecht": "w",
        },
        WER,
    )
    ben = v.anlegen({"vorname": "Ben", "nachname": "Muster", "geburtstag": "--05-06", "geschlecht": "m"}, WER)
    cem = v.anlegen(
        {"vorname": "Cem", "nachname": "Beispiel", "geburtstag": "2000-02-29", "geschlecht": "m"}, WER
    )
    v.anlegen({"vorname": "Dora", "nachname": "Test", "kennengelernt": "Nachbarin"}, WER)
    v.beziehung_setzen(ben, "kind", anna, WER)
    v.beziehung_setzen(cem, "freund", ben, WER)


def main() -> None:
    dienst = Anmeldedienst("http://127.0.0.1:8001")
    anmeldung = uvicorn.Server(uvicorn.Config(dienst.app, port=8001, log_level="warning"))
    threading.Thread(target=anmeldung.run, daemon=True).start()

    ordner = WURZEL / "data" / "vorschau"
    store = Store(ordner)
    dav = Dav(ordner, store)
    if not store.verlauf():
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
