"""Everyone who signs in has an account: a folder of its own with contacts, history, keys and settings.

Whoever handles a request first finds the account, by session, key or token, and from then on only has the
objects of this one. Nothing below this module knows that there are others.
"""

import hashlib
import logging
import re
import sqlite3
import threading
from pathlib import Path

from .dav import Dav, password_from, unauthorized
from .i18n import select_language
from .service import ContactService
from .store import Store

ACCOUNT_ID = re.compile(r"[0-9a-f]{32}")  # see `account_id`. Any other folder is none of ours

log = logging.getLogger(__name__)


class Account:
    def __init__(self, number: str, store: Store, dav: Dav):
        self.id, self.store, self.dav = number, store, dav
        self.service = ContactService(dav, store)  # also completes what an interruption left open


class Accounts:
    def __init__(self, folder: Path):
        self.folder = folder / "accounts"
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._accounts = {}
        for number in sorted(f.name for f in self.folder.iterdir() if ACCOUNT_ID.fullmatch(f.name)):
            try:
                self._accounts[number] = self._load(number)
            except Exception:  # the others should still get in
                log.exception("The account %s can't be opened", number)

    def _load(self, number: str) -> Account:
        store = Store(self.folder / number)
        return Account(number, store, Dav(self.folder / number, store))

    def all(self) -> list[Account]:
        return list(self._accounts.values())

    def get(self, number: str) -> Account | None:
        return self._accounts.get(number)

    def known(self, sub: str) -> Account | None:
        return self.get(account_id(sub))

    def open(self, sub: str, name: str = "", username: str = "") -> Account:
        """The account of this person. The first time it is created, empty."""
        number = account_id(sub)
        with self._lock:
            if number not in self._accounts:
                first_time = not (self.folder / number).exists()
                self._accounts[number] = self._load(number)
                if first_time:  # nothing has changed for somebody who starts now
                    self._accounts[number].store.see_news()
        account = self._accounts[number]
        if name and name != account.store.name:
            account.store.set_name(name)
        # In the sign-in of devices a colon separates name and password.
        if username and ":" not in username and username != account.store.username:
            account.store.set_username(username)
        return account

    def with_key(self, secret: str, *kinds: str) -> tuple[Account, dict] | None:
        """Whose key or app password this is."""
        failed = None
        for account in self.all():
            try:
                if key := account.store.check_key(secret, *kinds):
                    return account, key
            except sqlite3.Error as error:
                log.exception("The keys of the account %s can't be read", account.id)
                failed = error
        if failed:  # it may be a key of that account, so nobody should hear that it is wrong
            raise failed
        return None

    def sync(self, environ, start_response):
        """The address for devices (WSGI). It is the same for everyone, the password decides."""
        password = password_from(environ.get("HTTP_AUTHORIZATION", ""))
        found = password and self.with_key(password, "dav")
        if not found:
            return unauthorized(start_response)
        account, _ = found
        select_language(account.store.language)
        return account.dav(environ, start_response)


def account_id(sub: str) -> str:
    """The name of the folder. What the identity provider calls somebody may contain anything."""
    return hashlib.sha256(sub.encode()).hexdigest()[:32]
