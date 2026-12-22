"""Sync with the devices.

Radicale speaks the protocol and stores the vCards. This layer in front of it checks the app
passwords, keeps the history and makes sure that the birthday calendar matches the contacts.
"""

import base64
import hashlib
import io
import logging
import re
import shutil
import threading
import uuid
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote

import radicale.app
import radicale.config
from radicale.item import get_etag
from radicale.pathutils import sanitize_path

from . import conflicts, presence, vcard
from .entries import participants
from .i18n import t
from .photos import fitted
from .store import NO_EXTRAS, Store
from .text import searchable

USER = "me"
INTERNAL = "system"
ADDRESS_BOOK = f"/{USER}/contacts/"
CALENDAR = f"/{USER}/birthdays/"
# Contacts the devices don't get. No rule below lets them in, so for them it doesn't exist.
HIDDEN = f"/{USER}/hidden/"

RIGHTS = f"""
[system]
user: {INTERNAL}
collection: .*
permissions: RrWw

[root]
user: {USER}
collection: ({USER})?
permissions: R

[contacts]
user: {USER}
collection: {USER}/contacts
permissions: rw

[birthdays]
user: {USER}
collection: {USER}/birthdays
permissions: r
"""

MAX_REQUEST_SIZE = 20_000_000
ALLOWED_METHODS = {"GET", "HEAD", "OPTIONS", "PROPFIND", "REPORT", "PUT", "DELETE"}
NS = {"D": "DAV:", "CR": "urn:ietf:params:xml:ns:carddav"}
QUERY_ALL = (
    '<{a}:{a2}-query xmlns:D="DAV:" xmlns:{a}="urn:ietf:params:xml:ns:{ns}">'
    "<D:prop><D:getetag/><{a}:{d}-data/></D:prop></{a}:{a2}-query>"
)

log = logging.getLogger(__name__)


class Conflict(Exception):
    """The contact has been changed somewhere else in the meantime."""


class Dav:
    def __init__(self, folder: Path, store: Store):
        self.store, self.folder = store, folder / "radicale"
        self.lock = threading.RLock()
        rights = folder / "radicale-rights.ini"
        rights.write_text(RIGHTS)
        configuration = radicale.config.load()
        configuration.update(
            {
                "auth": {"type": "remote_user", "delay": "0"},
                "rights": {
                    "type": "from_file",
                    "file": str(rights),
                    "permit_delete_collection": "False",
                    "permit_overwrite_collection": "False",
                },
                "storage": {"filesystem_folder": str(self.folder), "strict_preconditions": "True"},
                "web": {"type": "none"},
                "logging": {"level": "warning"},
            },
            "peoplebase",
        )
        self._radicale = radicale.app.Application(configuration)
        # What `save` was told about a contact whose details aren't stored yet.
        self._coming: dict[str, dict] = {}
        self._set_up()
        self.refresh()

    # --- Access for the devices (WSGI) ---

    def __call__(self, environ, start_response):
        actor = self._authenticate(environ.pop("HTTP_AUTHORIZATION", ""))
        # Radicale takes some X headers for the user or the path. Only this layer decides here.
        for name in [
            name
            for name in environ
            if name.startswith("HTTP_X_") or name in ("REMOTE_USER", "HTTP_REMOTE_USER")
        ]:
            del environ[name]
        if actor is None:
            return unauthorized(start_response)
        environ["REMOTE_USER"] = USER
        # Otherwise the check below would miss someone writing `/me//contacts/` or `put`.
        environ["REQUEST_METHOD"] = environ["REQUEST_METHOD"].upper()
        environ["PATH_INFO"] = sanitize_path(_as_text(environ.get("PATH_INFO", "")))
        body = _body(environ)
        if environ["REQUEST_METHOD"] not in ALLOWED_METHODS:
            status, headers, content = "403 Forbidden", [("Content-Length", "0")], b""
        elif body is None:
            status, headers, content = "413 Content Too Large", [("Content-Length", "0")], b""
        elif environ["REQUEST_METHOD"] == "PUT" and self._seen(environ["PATH_INFO"], body):
            status, headers, content = "204 No Content", [("Content-Length", "0")], b""
        else:
            _with_body(environ, body)
            status, headers, content = self._execute(environ, actor, device=True)
        start_response(status, headers)
        return [content]

    def _authenticate(self, header: str) -> str | None:
        password = password_from(header)
        key = password and self.store.check_key(password, "dav")
        return key["name"] if key else None

    def _seen(self, path: str, body: bytes) -> bool:
        """A device that dismisses a reminder uploads the whole event. The calendar is read-only, so only
        the note about the reminder is taken, and only if the day and the title are still ours. Without an
        ETag in the answer the device reads the event again."""
        if not path.startswith(CALENDAR):
            return False
        with self.lock:
            status, headers, content = self._raw(self._request("GET", path))
            if not status.startswith("200"):
                return False
            stored, sent = content.decode(), body.decode(errors="replace")
            if _what_happens(sent) != _what_happens(stored):
                return False
            noted = _with_notes(stored, sent)
            if _content_lines(noted) != _content_lines(stored):
                self._internal(
                    "PUT",
                    path,
                    noted,
                    INTERNAL,
                    CONTENT_TYPE="text/calendar; charset=utf-8",
                    HTTP_IF_MATCH=dict(headers)["ETag"],
                )
            return True

    # --- Contacts for the rest of the app ---

    def cards(self) -> dict[str, tuple[str, str, str]]:
        """All contacts, also those the devices don't get: UID -> (path, ETag, vCard)."""
        return {uid: card for book in (HIDDEN, ADDRESS_BOOK) for uid, card in self._cards(book)}

    def _cards(self, book: str):
        for path, etag, text in self._list(book, "CR", "addressbook", "address", "carddav"):
            try:
                uid = vcard.parse(text).uid.value
            except Exception:
                log.exception("The card %s is unreadable", path)
                continue
            yield uid, (path, etag, text)

    def save(
        self, uid: str, text: str, etag: str | None, actor: str | None, extras: dict | None = None
    ) -> None:
        """Writes a contact. `etag=None` means that it must not exist yet. Without an `actor` the change
        is in the history already. `extras` are the details that are about to be stored with it."""
        with self.lock:
            if extras is not None:
                self._coming[uid] = extras
            try:
                existing = self.cards().get(uid)
                if existing:
                    path = existing[0]
                else:  # A new one goes straight to where it belongs, no device sees it on the way.
                    path = f"{self._book(uid, text, self.store.extras(), self.store.device_rules())}"
                    path += _file_name(uid)
                condition = {"HTTP_IF_MATCH": etag} if etag else {"HTTP_IF_NONE_MATCH": "*"}
                self._internal(
                    "PUT", path, text, actor, CONTENT_TYPE="text/vcard; charset=utf-8", **condition
                )
            finally:
                self._coming.pop(uid, None)

    # --- Who the devices get ---

    def refresh(self) -> None:
        """Brings everything that follows from the contacts up to date."""
        with self.lock:
            self.arrange()
            self.sync_birthdays()

    def arrange(self) -> None:
        """Moves each contact to the address book it belongs to. For devices that is deleting or adding
        it. The card stays exactly as it is."""
        with self.lock:
            extras, rules = self.store.extras(), self.store.device_rules()
            for book in (HIDDEN, ADDRESS_BOOK):
                for uid, (path, etag, text) in list(self._cards(book)):
                    target = self._book(uid, text, extras, rules)
                    if target != book:
                        self._move(uid, path, etag, text, target)

    def _book(self, uid: str, text: str, extras: dict, rules: tuple[str, ...]) -> str:
        extra = self._coming.get(uid) or extras.get(uid, NO_EXTRAS)
        try:
            away = presence.off_devices(lambda: vcard.as_dict(vcard.parse(text)), extra, rules)
        except Exception:
            log.exception("The rules can't be applied to %s", uid)
            return ADDRESS_BOOK
        return HIDDEN if away else ADDRESS_BOOK

    def _move(self, uid: str, path: str, etag: str, text: str, book: str) -> None:
        target = book + path.rsplit("/", 1)[1]
        there = self._card(target)
        if there is not None and vcard.parse(there).uid.value != uid:
            target, there = book + _file_name(uid), self._card(book + _file_name(uid))
        if there is None:
            self._write("PUT", target, text, HTTP_IF_NONE_MATCH="*")
        elif not vcard.same_card(there, text):  # An interrupted move leaves two equal copies only.
            log.warning("The contact %s exists twice, both copies are kept", uid)
            return
        self._write("DELETE", path, HTTP_IF_MATCH=etag)

    def _write(self, method: str, path: str, content: str = "", **extra) -> None:
        """Past the history: nothing about the contact changes."""
        request = self._request(method, path, content, CONTENT_TYPE="text/vcard; charset=utf-8", **extra)
        status = self._raw(request)[0]
        if not status.startswith("2"):
            raise RuntimeError(f"{method} {path}: {status}")

    def delete(self, uid: str, etag: str, actor: str | None) -> None:
        with self.lock:
            existing = self.cards().get(uid)
            if existing is None:
                raise Conflict(t("That contact no longer exists."))
            self._internal("DELETE", existing[0], "", actor, HTTP_IF_MATCH=etag)

    def forget_deleted(self) -> None:
        """Radicale remembers deleted cards by file name, for the devices. Without that they compare
        all contacts once, and whoever hasn't seen a deletion yet notices it then."""
        with self.lock, self._radicale._storage.acquire_lock("w"):
            for cache in list(self.folder.rglob(".Radicale.cache")):
                shutil.rmtree(cache)

    # --- Birthday calendar ---

    def sync_birthdays(self) -> None:
        """Computes the calendar from scratch and writes only what differs."""
        with self.lock:
            expected, extras, cards = {}, self.store.extras(), self.cards()
            for uid, (_, _, text) in cards.items():
                # Nobody needs to buy a present for somebody who has died.
                deceased = extras.get(uid, {}).get("deceased")
                reminders = () if deceased else self.store.reminders
                if not presence.in_calendar(extras.get(uid, NO_EXTRAS)):
                    continue
                try:
                    event = birthday_event(uid, vcard.parse(text), reminders)
                except Exception:
                    log.exception("The birthday of %s is unreadable", uid)
                    continue
                if event:
                    expected[f"{CALENDAR}{_event_id(uid)}.ics"] = event
            for event_id, event in self._every_year(cards, extras):
                expected[f"{CALENDAR}{event_id}.ics"] = event
            current = {
                path: (etag, text)
                for path, etag, text in self._list(CALENDAR, "C", "calendar", "calendar", "caldav")
            }
            for path, text in expected.items():
                if path in current:
                    text = _with_notes(text, current[path][1])
                if path in current and _content_lines(current[path][1]) == _content_lines(text):
                    continue
                condition = {"HTTP_IF_MATCH": current[path][0]} if path in current else {}
                self._internal(
                    "PUT", path, text, INTERNAL, CONTENT_TYPE="text/calendar; charset=utf-8", **condition
                )
            for path in current.keys() - expected.keys():
                self._internal("DELETE", path, "", INTERNAL)

    def _every_year(self, cards: dict, extras: dict):
        """(ID, event) of the marked events and of the days of death somebody chose."""
        names = {
            uid: vcard.display_name(vcard.parse(text))
            for uid, (_, _, text) in cards.items()
            if presence.in_calendar(extras.get(uid, NO_EXTRAS))  # archived or left out
        }
        for e in self.store.entries():
            about = sorted((names[u] for u in participants(e) & names.keys()), key=searchable)
            if e["kind"] == "event" and e["yearly"] and about:
                people = (
                    about[0] if len(about) == 1 else t("{a} and {b}", a=", ".join(about[:-1]), b=about[-1])
                )
                number = _event_id(f"{e['id']}", "event")
                title = t("{title}: {names}", title=e["title"], names=people)
                yield number, _yearly_event(number, e["date"], title, self.store.reminders)
        for uid, k in extras.items():
            if uid in names and k["death_yearly"] and len(k["death_date"]) == 10:
                number = _event_id(uid, "death")
                title = t("Anniversary of death: {name}", name=names[uid])
                yield number, _yearly_event(number, k["death_date"], title, ())  # quietly, without an alarm

    # --- Internals ---

    def _execute(self, environ, actor: str | None, device: bool = False) -> tuple[str, list, bytes]:
        method, path = environ["REQUEST_METHOD"], environ.get("PATH_INFO", "")
        # Devices are only let into the address book. The rest of the app also writes the hidden one.
        books = ADDRESS_BOOK if device else (ADDRESS_BOOK, HIDDEN)
        if method not in ("PUT", "DELETE") or not path.startswith(books):
            return self._raw(environ)
        with self.lock:
            before = self._card(path)
            if device and method == "PUT" and before is None and (kept := self._hidden_one(environ, path)):
                return self._keep_for_hidden(path, *kept, actor, environ.get("HTTP_IF_MATCH", ""))
            amended = method == "PUT" and self._clean(environ, path, before)
            sent = environ["wsgi.input"].getvalue()
            response = self._raw(environ)
            if device and method == "PUT" and before is not None and response[0].startswith("412"):
                # What is saved from here is in the history and the calendar already.
                return self._settle(path, before, sent, environ.get("HTTP_IF_MATCH", ""), actor, response)
            if amended:  # The device should load the contact again, it is no longer the one it sent.
                response = _without_etag(response)
            if response[0].startswith("2"):
                after = self._card(path)
                if before != after:
                    uid = vcard.parse(after or before).uid.value
                    # The contact is saved. The device must not see a later failure as an error.
                    try:
                        if actor is not None:
                            self.store.record(actor, "contact", uid, before, after)
                    except Exception:
                        log.exception("A change to %s is missing from the history", uid)
                    try:
                        if device and before is None:
                            self._stays_on_the_device(uid, after, actor)
                        self.refresh()
                    except Exception:
                        log.exception("The birthday calendar or the address books are out of date")
            return response

    def _stays_on_the_device(self, uid: str, text: str, actor: str) -> None:
        """A contact made on a device stays there, even if the rules would not send it."""
        extras, rules = self.store.extras(), self.store.device_rules()
        extra = extras.get(uid, NO_EXTRAS)
        if presence.off_devices(lambda: vcard.as_dict(vcard.parse(text)), extra, rules) == "rules":
            self.store.set_extras(uid, {**extra, "on_devices": "always"}, actor)

    def _hidden_one(self, environ, path: str) -> tuple[str, str, str] | None:
        """For a device sending a contact it shouldn't have any more: UID, what we have, what it sent."""
        sent = environ["wsgi.input"].getvalue()
        try:
            text = sent.decode()
            uid = vcard.parse(text).uid.value
        except Exception:  # noqa: BLE001 - not a card the app can read, Radicale's answer stands
            return None
        hidden = dict(self._cards(HIDDEN)).get(uid)
        return (uid, hidden[2], text) if hidden else None

    def _keep_for_hidden(
        self, path: str, uid: str, current: str, sent: str, actor: str, if_match: str
    ) -> tuple[str, list, bytes]:
        """Nothing is refused and nothing appears twice: a change waits for the owner, and the device
        is told that the card is gone."""
        base = self._version(uid, if_match.strip())
        if not any(known and vcard.same_card(sent, known) for known in (current, base)):
            self.store.add_conflict(uid, actor, sent, base)
        # Without the old version the device doesn't know this file is gone. An empty card that
        # comes and goes tells it at its next sync.
        if not if_match:
            empty = f"BEGIN:VCARD\r\nVERSION:3.0\r\nUID:{uid}\r\nFN:-\r\nN:-;;;;\r\nEND:VCARD\r\n"
            self._write("PUT", path, empty, HTTP_IF_NONE_MATCH="*")
            self._write("DELETE", path)
        return "204 No Content", [("Content-Length", "0")], b""

    def _settle(self, path: str, current: str, sent: bytes, if_match: str, actor: str, refused) -> tuple:
        """A device changed a contact that was changed elsewhere in the meantime. What can be joined is
        joined. Otherwise its version waits for the owner, and the device takes the current one."""
        try:
            text = sent.decode()
            uid = vcard.parse(current).uid.value
            if vcard.parse(text).uid.value != uid:
                return refused
        except Exception:  # noqa: BLE001 - not a card the app can read, Radicale's answer stands
            return refused
        base = self._version(uid, if_match.strip())
        try:
            together = conflicts.joined(base, current, text)[0] if base else None
        except Exception:
            log.exception("The versions of %s could not be joined", uid)
            together = None
        if together is None:
            self.store.add_conflict(uid, actor, text, base)
            return refused
        if vcard.same_card(together, current):
            return "204 No Content", [("Content-Length", "0")], b""
        request = self._request(
            "PUT", path, together, CONTENT_TYPE="text/vcard; charset=utf-8", HTTP_IF_MATCH=get_etag(current)
        )
        return _without_etag(self._execute(request, actor))

    def _version(self, uid: str, etag: str) -> str | None:
        """The version of the card that had this ETag, from the history."""
        for text in self.store.versions(uid) if etag else ():
            if etag in {get_etag(text), get_etag(_as_radicale_writes(text))}:
                return text
        return None

    @staticmethod
    def _clean(environ, path: str, before: str | None) -> bool:
        data = environ["wsgi.input"].read()
        try:
            text = data.decode()
        except UnicodeDecodeError:
            text = None
        new = text
        if text is not None:
            uid = vcard.parse(before).uid.value if before else str(uuid.uuid5(uuid.NAMESPACE_URL, path))
            new = fitted(vcard.cleaned(text, uid))
        _with_body(environ, data if new is None else new.encode())
        return new != text

    def _raw(self, environ) -> tuple[str, list, bytes]:
        headers: list = []
        parts = self._radicale(environ, lambda status, lines, *_: headers.extend((status, lines)))
        return headers[0], headers[1], b"".join(parts)

    def _request(self, method: str, path: str, content: str = "", **extra) -> dict:
        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "SCRIPT_NAME": "",
            "REMOTE_USER": INTERNAL,
            "REMOTE_ADDR": "internal",
            "SERVER_NAME": "internal",
            "SERVER_PORT": "80",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "wsgi.url_scheme": "http",
            "wsgi.errors": io.StringIO(),
            **extra,
        }
        _with_body(environ, content.encode())
        return environ

    def _internal(
        self, method: str, path: str, content: str = "", actor: str | None = INTERNAL, **extra
    ) -> bytes:
        status, _, response = self._execute(self._request(method, path, content, **extra), actor)
        if status.startswith(("409", "412")):
            raise Conflict(t("This contact has changed in the meantime. Please reload and try again."))
        if not status.startswith("2"):
            raise RuntimeError(f"{method} {path}: {status}")
        return response

    def _card(self, path: str) -> str | None:
        if path == ADDRESS_BOOK:
            return None
        status, _, content = self._raw(self._request("GET", path))
        return content.decode() if status.startswith("200") else None

    def _list(self, collection: str, a: str, a2: str, d: str, ns: str):
        response = self._internal(
            "REPORT", collection, QUERY_ALL.format(a=a, a2=a2, d=d, ns=ns), HTTP_DEPTH="1"
        )
        for item in ET.fromstring(vcard.FORBIDDEN_CHARS.sub("", response.decode())).findall("D:response", NS):
            text = item.findtext(f".//{{urn:ietf:params:xml:ns:{ns}}}{d}-data")
            if text:
                yield (
                    unquote(item.findtext("D:href", "", NS)),
                    item.findtext(".//D:getetag", "", NS),
                    text,
                )

    def _set_up(self) -> None:
        collections = (
            (f"/{USER}/", "", ""),
            (ADDRESS_BOOK, '<CR:addressbook xmlns:CR="urn:ietf:params:xml:ns:carddav"/>', t("Contacts")),
            (CALENDAR, '<C:calendar xmlns:C="urn:ietf:params:xml:ns:caldav"/>', t("Birthdays")),
            (HIDDEN, '<CR:addressbook xmlns:CR="urn:ietf:params:xml:ns:carddav"/>', "Hidden"),
        )
        for path, resource_type, name in collections:
            if self._raw(self._request("PROPFIND", path, HTTP_DEPTH="0"))[0].startswith("207"):
                continue
            body = resource_type and (
                '<D:mkcol xmlns:D="DAV:"><D:set><D:prop>'
                f"<D:resourcetype><D:collection/>{resource_type}</D:resourcetype>"
                f"<D:displayname>{name}</D:displayname></D:prop></D:set></D:mkcol>"
            )
            self._internal("MKCOL", path, body)


def _file_name(uid: str) -> str:
    return hashlib.sha256(uid.encode()).hexdigest()[:32] + ".vcf"


def password_from(header: str) -> str | None:
    """The app password in an `Authorization` header. It decides alone, the user name can be anything."""
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "basic":
        return None
    try:
        _, _, password = base64.b64decode(value).decode().partition(":")
    except ValueError:
        return None
    return password.strip() or None


def unauthorized(start_response) -> list[bytes]:
    challenge = ("WWW-Authenticate", 'Basic realm="Peoplebase", charset="UTF-8"')
    start_response("401 Unauthorized", [challenge, ("Content-Length", "0")])
    return [b""]


def _body(environ) -> bytes | None:
    """The whole content, even without a length header. None: too big."""
    parts, total = [], 0
    while part := environ["wsgi.input"].read(65536):
        parts.append(part)
        total += len(part)
        if total > MAX_REQUEST_SIZE:
            return None
    return b"".join(parts)


def _as_radicale_writes(text: str) -> str:
    try:
        return vcard.parse(text).serialize()
    except Exception:  # noqa: BLE001 - an unreadable old version is simply no candidate
        return text


def _without_etag(response: tuple[str, list, bytes]) -> tuple[str, list, bytes]:
    """So that the device loads the contact again."""
    return response[0], [(k, v) for k, v in response[1] if k.lower() != "etag"], response[2]


def _with_body(environ, data: bytes) -> None:
    environ.pop("HTTP_TRANSFER_ENCODING", None)
    environ["CONTENT_LENGTH"] = str(len(data))
    environ["wsgi.input"] = io.BytesIO(data)


def _as_text(path: str) -> str:
    """WSGI servers pass UTF-8 disguised as Latin-1, Radicale expects real text."""
    try:
        return path.encode("latin-1").decode()
    except UnicodeError:
        return path


def _event_id(key: str, kind: str = "birthday") -> str:
    return f"{kind}-" + hashlib.sha256(key.encode()).hexdigest()[:32]


def _content_lines(ics: str) -> list[str]:
    return sorted(z for z in ics.replace("\r\n ", "").splitlines() if z)


# What devices add to an event when a reminder has been dismissed or put off.
NOTES = ("ACKNOWLEDGED", "X-MOZ-LASTACK", "X-MOZ-SNOOZE-TIME", "X-WR-ALARMUID")


def _lines(ics: str) -> list[str]:
    return [z for z in re.sub(r"\r?\n[ \t]", "", ics).splitlines() if z]


def _name(line: str) -> str:
    return re.split("[;:]", line, maxsplit=1)[0].upper()


def _value(line: str) -> str:
    return line.partition(":")[2]


def _what_happens(ics: str) -> list[tuple[str, str]]:
    """Day and title of the events in a calendar text, however a device writes them."""
    found, inside = [], []
    for line in _lines(ics):
        if _name(line) == "BEGIN":
            inside.append(_value(line).upper())
        elif _name(line) == "END" and inside:
            inside.pop()
        elif inside[-1:] == ["VEVENT"] and _name(line) in ("DTSTART", "SUMMARY", "RECURRENCE-ID"):
            found.append((_name(line), _value(line).replace("\\", "")))
    return sorted(found)


def _notes(ics: str) -> dict[str, list[str]]:
    """The notes by where they are: the trigger of an alarm, or "" for the event itself."""
    found: dict[str, list[str]] = {}
    alarm = None
    for line in _lines(ics):
        name = _name(line)
        if name == "BEGIN" and _value(line).upper() == "VALARM":
            alarm, trigger, notes = True, "", []
        elif name == "END" and _value(line).upper() == "VALARM" and alarm:
            if notes:
                found[trigger] = notes
            alarm = None
        elif alarm and name == "TRIGGER":
            trigger = _value(line)
        elif name in NOTES:
            (notes if alarm else found.setdefault("", [])).append(line)
    return found


def _with_notes(ics: str, other: str) -> str:
    """`ics` with the notes of `other`. Where `other` has none, those of `ics` stay."""
    notes = _notes(ics) | _notes(other)
    result, alarm = [], None
    for line in _lines(ics):
        name = _name(line)
        if name == "BEGIN" and _value(line).upper() == "VALARM":
            alarm = [line]
        elif alarm is not None:
            if name not in NOTES:
                alarm.append(line)
            if name == "END":
                trigger = next((_value(z) for z in alarm if _name(z) == "TRIGGER"), "")
                result += [*alarm[:-1], *notes.get(trigger, []), alarm[-1]]
                alarm = None
        elif name not in NOTES:
            if name == "END" and _value(line).upper() == "VEVENT":
                result += notes.get("", [])
            result.append(line)
    return "\r\n".join([*result, ""])


def _escaped(text: str) -> str:
    for char in "\\;,":
        text = text.replace(char, "\\" + char)
    return text.replace("\n", " ")


REMIND_AT = 9  # o'clock. The events last all day and would otherwise be announced at midnight.


def _alarm(days_before: int, title: str) -> list[str]:
    """Relative to the start of the day, so that it fits every year and 28 February as well."""
    hours = REMIND_AT - 24 * days_before
    days, rest = divmod(abs(hours), 24)
    trigger = f"PT{hours}H" if hours >= 0 else f"-P{f'{days}D' if days else ''}T{rest}H"
    return ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{title}", f"TRIGGER:{trigger}", "END:VALARM"]


def birthday_event(uid: str, card, reminders: tuple[int, ...]) -> str | None:
    """The event depends only on contact, language and reminders: same contact, same event."""
    when = vcard.birthday(card)
    if when is None:
        return None
    title = t("Birthday: {name}", name=vcard.display_name(card))
    return _yearly_event(_event_id(uid), when, title, reminders)


def _yearly_event(event_id: str, when: str, title: str, reminders: tuple[int, ...]) -> str | None:
    """`when` is `YYYY-MM-DD` or `--MM-DD`. The year, if known, is added to the title."""
    without_year = when.startswith("--")
    year = 2000 if without_year else int(when[:4])
    month, day = int(when[-5:-3]), int(when[-2:])
    try:
        start = date(year, month, day)
    except ValueError:
        return None
    # What happened on 29 February is on the 28th in other years.
    rule = "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1" if (month, day) == (2, 29) else "FREQ=YEARLY"
    title = _escaped(title + ("" if without_year else f" ({year})"))
    return "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//Peoplebase//Birthdays//EN",
            "BEGIN:VEVENT",
            f"UID:{event_id}",
            "DTSTAMP:20000101T000000Z",
            f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
            f"DTEND;VALUE=DATE:{start + timedelta(days=1):%Y%m%d}",
            f"RRULE:{rule}",
            f"SUMMARY:{title}",
            "TRANSP:TRANSPARENT",
            *(line for days in reminders for line in _alarm(days, title)),
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )
