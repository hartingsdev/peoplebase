"""Befehle: Dienst starten, aus Monica übernehmen, exportieren."""

import argparse
import os
from pathlib import Path

import uvicorn

from .app import Einstellungen, anwendung
from .dav import Dav
from .monica import NichtUebernehmbar, einlesen, uebernehmen
from .service import Verwaltung
from .store import Store


def _verwaltung() -> Verwaltung:
    ordner = Path(os.environ.get("DATEN", "data"))
    store = Store(ordner)
    return Verwaltung(Dav(ordner, store), store)


def main(argumente: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="kontakte")
    befehle = p.add_subparsers(dest="befehl", required=True)
    start = befehle.add_parser("start", help="Dienst starten")
    start.add_argument("--host", default="127.0.0.1")
    start.add_argument("--port", type=int, default=8000)
    monica = befehle.add_parser("monica", help="aus einer mysqldump-Sicherung von Monica übernehmen")
    monica.add_argument("sicherung", type=Path)
    monica.add_argument("--fotos", type=Path, help="Monicas Ablageordner (storage/app/public)")
    monica.add_argument("--schreiben", action="store_true", help="wirklich übernehmen, sonst nur prüfen")
    export = befehle.add_parser("export", help="alle Daten als ZIP schreiben")
    export.add_argument("ziel", type=Path)
    a = p.parse_args(argumente)

    if a.befehl == "start":
        uvicorn.run(anwendung(Einstellungen.aus_umgebung()), host=a.host, port=a.port)
    elif a.befehl == "export":
        a.ziel.write_bytes(_verwaltung().export())
    else:
        try:
            daten = einlesen(a.sicherung.read_text(), a.fotos)
            for name, zahl in daten.zahlen.items():
                print(f"{name}: {zahl}")
            print(*daten.hinweise, sep="\n")
            if a.schreiben:
                uebernehmen(daten, _verwaltung())
                print("Übernommen und geprüft.")
            else:
                print("Probelauf, nichts geschrieben. Mit --schreiben wird übernommen.")
        except NichtUebernehmbar as fehler:
            raise SystemExit(str(fehler)) from fehler
