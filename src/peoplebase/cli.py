"""Commands: run the service, export."""

import argparse
import os
from pathlib import Path

import uvicorn

from .app import Settings, create_app
from .dav import Dav
from .service import ContactService
from .store import Store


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
        uvicorn.run(create_app(Settings.from_env()), host=a.host, port=a.port)
    else:
        a.target.write_bytes(_service().export())
