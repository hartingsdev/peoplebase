"""Commands: run the service, export an account, make a hash for ADMIN_TOKEN."""

import argparse
import os
import secrets
import signal
import sys
from getpass import getpass
from pathlib import Path

import uvicorn

from .accounts import Account, Accounts
from .admin import hash_token
from .app import Settings, create_app
from .i18n import select_language
from .schema import STEPS

STOP_WITHIN = 3  # seconds that open requests get to finish


def _account(number: str | None) -> Account:
    accounts = Accounts(Path(os.environ.get("DATA_DIR", "data")))
    if number is None and len(accounts.all()) == 1:
        return accounts.all()[0]
    if account := accounts.get(number or ""):
        return account
    known = "".join(f"\n{a.id}  {a.store.name}" for a in accounts.all())
    raise SystemExit(
        f"Choose one of the accounts with --account:{known}" if known else "There is no account yet."
    )


def main(arguments: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="peoplebase")
    commands = p.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="start the service")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    export = commands.add_parser("export", help="write all data of an account to a ZIP file")
    export.add_argument("target", type=Path)
    export.add_argument("--account", help="which one, if there are several")
    commands.add_parser("admin-token", help="make a hash of a token for ADMIN_TOKEN")
    a = p.parse_args(arguments)

    if a.command == "serve":
        signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # uvicorn calls this once it has finished
        settings = Settings.from_env()
        app = create_app(settings)
        print(f"Peoplebase {settings.version}, database version {len(STEPS)}", flush=True)
        # Which proxy to believe is decided by TRUSTED_PROXIES, uvicorn would trust 127.0.0.1 by itself.
        uvicorn.run(app, host=a.host, port=a.port, timeout_graceful_shutdown=STOP_WITHIN, proxy_headers=False)
    elif a.command == "admin-token":
        token = getpass("Token (empty for a random one): ")
        if not token:
            token = secrets.token_urlsafe(32)
            print(f"Token: {token}\nKeep it in your password manager, it is only shown now.")
        print(f"For ADMIN_TOKEN (in a Compose file, write every $ as $$):\n{hash_token(token)}")
    else:
        account = _account(a.account)
        select_language(account.store.language)
        a.target.write_bytes(account.service.export())
