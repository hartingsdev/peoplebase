"""Befehle: Dienst starten, exportieren."""

import argparse
import os
from pathlib import Path

import uvicorn

from .app import Einstellungen, anwendung
from .dav import Dav
from .service import Verwaltung
from .store import Store


def _verwaltung() -> Verwaltung:
    ordner = Path(os.environ.get("DATEN", "data"))
    store = Store(ordner)
    return Verwaltung(Dav(ordner, store), store)


def main(argumente: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="peoplebase")
    befehle = p.add_subparsers(dest="befehl", required=True)
    start = befehle.add_parser("start", help="start the service")
    start.add_argument("--host", default="127.0.0.1")
    start.add_argument("--port", type=int, default=8000)
    export = befehle.add_parser("export", help="write all data to a ZIP file")
    export.add_argument("ziel", type=Path)
    a = p.parse_args(argumente)

    if a.befehl == "start":
        uvicorn.run(anwendung(Einstellungen.aus_umgebung()), host=a.host, port=a.port)
    else:
        a.ziel.write_bytes(_verwaltung().export())
