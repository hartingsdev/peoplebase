"""Abgleich mit den Geräten.

Radicale spricht das Protokoll und speichert die vCards. Diese Schicht davor prüft die
App-Passwörter, führt den Verlauf und hält den Geburtstagskalender passend zu den Kontakten.
"""

import base64
import hashlib
import io
import logging
import threading
import uuid
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote

import radicale.app
import radicale.config
from radicale.pathutils import sanitize_path

from . import vcard
from .sprache import t
from .store import Store

BENUTZER = "ich"
INTERN = "system"
BUCH = f"/{BENUTZER}/kontakte/"
KALENDER = f"/{BENUTZER}/geburtstage/"

RECHTE = f"""
[system]
user: {INTERN}
collection: .*
permissions: RrWw

[wurzel]
user: {BENUTZER}
collection: ({BENUTZER})?
permissions: R

[kontakte]
user: {BENUTZER}
collection: {BENUTZER}/kontakte
permissions: rw

[geburtstage]
user: {BENUTZER}
collection: {BENUTZER}/geburtstage
permissions: r
"""

GROESSTE_ANFRAGE = 20_000_000
ERLAUBT = {"GET", "HEAD", "OPTIONS", "PROPFIND", "REPORT", "PUT", "DELETE"}
NS = {"D": "DAV:", "CR": "urn:ietf:params:xml:ns:carddav"}
ALLE = (
    '<{a}:{a2}-query xmlns:D="DAV:" xmlns:{a}="urn:ietf:params:xml:ns:{ns}">'
    "<D:prop><D:getetag/><{a}:{d}-data/></D:prop></{a}:{a2}-query>"
)

log = logging.getLogger(__name__)


class Konflikt(Exception):
    """Der Kontakt wurde inzwischen woanders geändert."""


class Dav:
    def __init__(self, ordner: Path, store: Store):
        self.store = store
        self.sperre = threading.RLock()
        rechte = ordner / "radicale-rechte.ini"
        rechte.write_text(RECHTE)
        einstellungen = radicale.config.load()
        einstellungen.update(
            {
                "auth": {"type": "remote_user", "delay": "0"},
                "rights": {
                    "type": "from_file",
                    "file": str(rechte),
                    "permit_delete_collection": "False",
                    "permit_overwrite_collection": "False",
                },
                "storage": {"filesystem_folder": str(ordner / "radicale"), "strict_preconditions": "True"},
                "web": {"type": "none"},
                "logging": {"level": "warning"},
            },
            "peoplebase",
        )
        self._radicale = radicale.app.Application(einstellungen)
        self._einrichten()
        self.geburtstage_abgleichen()

    # --- Zugang für die Geräte (WSGI) ---

    def __call__(self, environ, start_response):
        wer = self._anmelden(environ.pop("HTTP_AUTHORIZATION", ""))
        # Radicale deutet einige X-Kopfzeilen als Benutzer oder Pfad. Hier entscheidet nur diese Schicht.
        for fremd in [
            k for k in environ if k.startswith("HTTP_X_") or k in ("REMOTE_USER", "HTTP_REMOTE_USER")
        ]:
            del environ[fremd]
        if wer is None:
            start_response(
                "401 Unauthorized",
                [("WWW-Authenticate", 'Basic realm="Peoplebase", charset="UTF-8"'), ("Content-Length", "0")],
            )
            return [b""]
        environ["REMOTE_USER"] = BENUTZER
        # Sonst griffe die Prüfung unten nicht, wenn jemand `/ich//kontakte/` oder `put` schreibt.
        environ["REQUEST_METHOD"] = environ["REQUEST_METHOD"].upper()
        environ["PATH_INFO"] = sanitize_path(_als_text(environ.get("PATH_INFO", "")))
        rumpf = _rumpf(environ)
        if environ["REQUEST_METHOD"] not in ERLAUBT:
            status, kopf, inhalt = "403 Forbidden", [("Content-Length", "0")], b""
        elif rumpf is None:
            status, kopf, inhalt = "413 Content Too Large", [("Content-Length", "0")], b""
        else:
            _mit_rumpf(environ, rumpf)
            status, kopf, inhalt = self._ausfuehren(environ, wer)
        start_response(status, kopf)
        return [inhalt]

    def _anmelden(self, kopf: str) -> str | None:
        art, _, wert = kopf.partition(" ")
        if art.lower() != "basic":
            return None
        try:
            name, _, passwort = base64.b64decode(wert).decode().partition(":")
        except ValueError:
            return None
        if name != BENUTZER:
            return None
        schluessel = self.store.schluessel_pruefen(passwort.strip(), "dav")
        return schluessel and schluessel["name"]

    # --- Kontakte für den Rest der Anwendung ---

    def karten(self) -> dict[str, tuple[str, str, str]]:
        """Alle Kontakte: UID -> (Pfad, Versionsstand, vCard)."""
        ergebnis = {}
        for pfad, etag, text in self._liste(BUCH, "CR", "addressbook", "address", "carddav"):
            try:
                uid = vcard.lesen(text).uid.value
            except Exception:
                log.exception("Die Karte %s ist nicht lesbar", pfad)
                continue
            ergebnis[uid] = (pfad, etag, text)
        return ergebnis

    def speichern(self, uid: str, text: str, etag: str | None, wer: str) -> None:
        """Schreibt einen Kontakt. `etag=None` heißt: Er darf noch nicht existieren."""
        with self.sperre:
            vorhanden = self.karten().get(uid)
            pfad = vorhanden[0] if vorhanden else f"{BUCH}{hashlib.sha256(uid.encode()).hexdigest()[:32]}.vcf"
            bedingung = {"HTTP_IF_MATCH": etag} if etag else {"HTTP_IF_NONE_MATCH": "*"}
            self._intern("PUT", pfad, text, wer, CONTENT_TYPE="text/vcard; charset=utf-8", **bedingung)

    def loeschen(self, uid: str, etag: str, wer: str) -> None:
        with self.sperre:
            vorhanden = self.karten().get(uid)
            if vorhanden is None:
                raise Konflikt(t("That contact no longer exists."))
            self._intern("DELETE", vorhanden[0], "", wer, HTTP_IF_MATCH=etag)

    # --- Geburtstagskalender ---

    def geburtstage_abgleichen(self) -> None:
        """Berechnet den Kalender neu und schreibt nur, was abweicht."""
        with self.sperre:
            soll = {}
            for uid, (_, _, text) in self.karten().items():
                try:
                    termin = geburtstagstermin(uid, vcard.lesen(text))
                except Exception:
                    log.exception("Der Geburtstag von %s ist nicht lesbar", uid)
                    continue
                if termin:
                    soll[f"{KALENDER}{_termin_id(uid)}.ics"] = termin
            ist = {
                pfad: (etag, text)
                for pfad, etag, text in self._liste(KALENDER, "C", "calendar", "calendar", "caldav")
            }
            for pfad, text in soll.items():
                if pfad in ist and _kern(ist[pfad][1]) == _kern(text):
                    continue
                bedingung = {"HTTP_IF_MATCH": ist[pfad][0]} if pfad in ist else {}
                self._intern(
                    "PUT", pfad, text, INTERN, CONTENT_TYPE="text/calendar; charset=utf-8", **bedingung
                )
            for pfad in ist.keys() - soll.keys():
                self._intern("DELETE", pfad, "", INTERN)

    # --- Innereien ---

    def _ausfuehren(self, environ, wer: str) -> tuple[str, list, bytes]:
        methode, pfad = environ["REQUEST_METHOD"], environ.get("PATH_INFO", "")
        if methode not in ("PUT", "DELETE") or not pfad.startswith(BUCH):
            return self._roh(environ)
        with self.sperre:
            vorher = self._karte(pfad)
            ergaenzt = methode == "PUT" and self._bereinigen(environ, pfad, vorher)
            antwort = self._roh(environ)
            if ergaenzt:  # Das Gerät soll den Kontakt neu laden, er ist nicht mehr der geschickte.
                antwort = (antwort[0], [(k, v) for k, v in antwort[1] if k.lower() != "etag"], antwort[2])
            if antwort[0].startswith("2"):
                nachher = self._karte(pfad)
                if vorher != nachher:
                    uid = vcard.lesen(nachher or vorher).uid.value
                    # Der Kontakt ist gespeichert. Was danach scheitert, darf das Gerät nicht als Fehler sehen.
                    try:
                        self.store.merken(wer, "kontakt", uid, vorher, nachher)
                    except Exception:
                        log.exception("Eine Änderung an %s fehlt im Verlauf", uid)
                    try:
                        self.geburtstage_abgleichen()
                    except Exception:
                        log.exception("Der Geburtstagskalender ist nicht aktuell")
            return antwort

    @staticmethod
    def _bereinigen(environ, pfad: str, vorher: str | None) -> bool:
        daten = environ["wsgi.input"].read()
        try:
            text = daten.decode()
        except UnicodeDecodeError:
            text = None
        neu = text
        if text is not None:
            uid = vcard.lesen(vorher).uid.value if vorher else str(uuid.uuid5(uuid.NAMESPACE_URL, pfad))
            neu = vcard.bereinigt(text, uid)
        _mit_rumpf(environ, daten if neu is None else neu.encode())
        return neu != text

    def _roh(self, environ) -> tuple[str, list, bytes]:
        kopf: list = []
        teile = self._radicale(environ, lambda status, zeilen, *_: kopf.extend((status, zeilen)))
        return kopf[0], kopf[1], b"".join(teile)

    def _anfrage(self, methode: str, pfad: str, inhalt: str = "", **weitere) -> dict:
        umgebung = {
            "REQUEST_METHOD": methode,
            "PATH_INFO": pfad,
            "SCRIPT_NAME": "",
            "REMOTE_USER": INTERN,
            "REMOTE_ADDR": "intern",
            "SERVER_NAME": "intern",
            "SERVER_PORT": "80",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "wsgi.url_scheme": "http",
            "wsgi.errors": io.StringIO(),
            **weitere,
        }
        _mit_rumpf(umgebung, inhalt.encode())
        return umgebung

    def _intern(self, methode: str, pfad: str, inhalt: str = "", wer: str = INTERN, **weitere) -> bytes:
        status, _, antwort = self._ausfuehren(self._anfrage(methode, pfad, inhalt, **weitere), wer)
        if status.startswith(("409", "412")):
            raise Konflikt(t("This contact has changed in the meantime. Please reload and try again."))
        if not status.startswith("2"):
            raise RuntimeError(f"{methode} {pfad}: {status}")
        return antwort

    def _karte(self, pfad: str) -> str | None:
        if pfad == BUCH:
            return None
        status, _, inhalt = self._roh(self._anfrage("GET", pfad))
        return inhalt.decode() if status.startswith("200") else None

    def _liste(self, sammlung: str, a: str, a2: str, d: str, ns: str):
        antwort = self._intern("REPORT", sammlung, ALLE.format(a=a, a2=a2, d=d, ns=ns), HTTP_DEPTH="1")
        for eintrag in ET.fromstring(vcard.UNZULAESSIG.sub("", antwort.decode())).findall("D:response", NS):
            text = eintrag.findtext(f".//{{urn:ietf:params:xml:ns:{ns}}}{d}-data")
            if text:
                yield (
                    unquote(eintrag.findtext("D:href", "", NS)),
                    eintrag.findtext(".//D:getetag", "", NS),
                    text,
                )

    def _einrichten(self) -> None:
        typen = (
            (f"/{BENUTZER}/", "", ""),
            (BUCH, '<CR:addressbook xmlns:CR="urn:ietf:params:xml:ns:carddav"/>', t("Contacts")),
            (KALENDER, '<C:calendar xmlns:C="urn:ietf:params:xml:ns:caldav"/>', t("Birthdays")),
        )
        for pfad, typ, name in typen:
            if self._roh(self._anfrage("PROPFIND", pfad, HTTP_DEPTH="0"))[0].startswith("207"):
                continue
            rumpf = typ and (
                '<D:mkcol xmlns:D="DAV:"><D:set><D:prop>'
                f"<D:resourcetype><D:collection/>{typ}</D:resourcetype>"
                f"<D:displayname>{name}</D:displayname></D:prop></D:set></D:mkcol>"
            )
            self._intern("MKCOL", pfad, rumpf)


def _rumpf(environ) -> bytes | None:
    """Der ganze Inhalt, auch ohne Längenangabe. None: zu groß."""
    teile, summe = [], 0
    while teil := environ["wsgi.input"].read(65536):
        teile.append(teil)
        summe += len(teil)
        if summe > GROESSTE_ANFRAGE:
            return None
    return b"".join(teile)


def _mit_rumpf(environ, daten: bytes) -> None:
    environ.pop("HTTP_TRANSFER_ENCODING", None)
    environ["CONTENT_LENGTH"] = str(len(daten))
    environ["wsgi.input"] = io.BytesIO(daten)


def _als_text(pfad: str) -> str:
    """WSGI-Server liefern UTF-8 als Latin-1 verkleidet, Radicale erwartet echten Text."""
    try:
        return pfad.encode("latin-1").decode()
    except UnicodeError:
        return pfad


def _termin_id(uid: str) -> str:
    return "geburtstag-" + hashlib.sha256(uid.encode()).hexdigest()[:32]


def _kern(ics: str) -> list[str]:
    return sorted(z for z in ics.replace("\r\n ", "").splitlines() if z)


def _maskiert(text: str) -> str:
    for zeichen in "\\;,":
        text = text.replace(zeichen, "\\" + zeichen)
    return text.replace("\n", " ")


def geburtstagstermin(uid: str, karte) -> str | None:
    """Der Termin hängt nur von Kontakt und Sprache ab: gleicher Kontakt, gleicher Termin."""
    wann = vcard.geburtstag(karte)
    if wann is None:
        return None
    ohne_jahr = wann.startswith("--")
    jahr = 2000 if ohne_jahr else int(wann[:4])
    monat, tag = int(wann[-5:-3]), int(wann[-2:])
    try:
        beginn = date(jahr, monat, tag)
    except ValueError:
        return None
    # Wer am 29. Februar Geburtstag hat, bekommt in anderen Jahren den 28.
    regel = "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1" if (monat, tag) == (2, 29) else "FREQ=YEARLY"
    titel = t("Birthday: {name}", name=vcard.anzeigename(karte)) + ("" if ohne_jahr else f" ({jahr})")
    return "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//Peoplebase//Geburtstage//DE",
            "BEGIN:VEVENT",
            f"UID:{_termin_id(uid)}",
            "DTSTAMP:20000101T000000Z",
            f"DTSTART;VALUE=DATE:{beginn:%Y%m%d}",
            f"DTEND;VALUE=DATE:{beginn + timedelta(days=1):%Y%m%d}",
            f"RRULE:{regel}",
            f"SUMMARY:{_maskiert(titel)}",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )
