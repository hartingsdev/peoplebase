"""Commands: run the service, export."""

import argparse
import os
import signal
import sys
from pathlib import Path

import uvicorn

from .app import Settings, create_app
from .dav import Dav
from .schema import STEPS
from .service import ContactService
from .store import Store

STOP_WITHIN = 3  # seconds that open requests get to finish


def _service() -> ContactService:
    folder = Path(os.environ.get("DATA_DIR", "data"))
    store = Store(folder)
    return ContactService(Dav(folder, store), store)


def main(arguments: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="peoplebase")
    commands = p.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="start the service")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    export = commands.add_parser("export", help="write all data to a ZIP file")
    export.add_argument("target", type=Path)
    a = p.parse_args(arguments)

    if a.command == "serve":
        signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # uvicorn calls this once it has finished
        settings = Settings.from_env()
        app = create_app(settings)
        print(f"Peoplebase {settings.version}, database version {len(STEPS)}", flush=True)
        uvicorn.run(app, host=a.host, port=a.port, timeout_graceful_shutdown=STOP_WITHIN)
    else:
        a.target.write_bytes(_service().export())
