"""SQLite-Speicher für alles, was nicht in eine vCard gehört."""

import hashlib
import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import i18n as sprache

SCHEMA = """
CREATE TABLE IF NOT EXISTS schluessel (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    art TEXT NOT NULL CHECK (art IN ('dav', 'api', 'api-lesen')),
    hash TEXT NOT NULL UNIQUE,
    angelegt TEXT NOT NULL,
    zuletzt TEXT,
    widerrufen TEXT
);
CREATE TABLE IF NOT EXISTS verlauf (
    id INTEGER PRIMARY KEY,
    zeit TEXT NOT NULL,
    wer TEXT NOT NULL,
    art TEXT NOT NULL,
    uid TEXT NOT NULL,
    vorher TEXT,
    nachher TEXT
);
CREATE INDEX IF NOT EXISTS verlauf_uid ON verlauf (uid);
CREATE TABLE IF NOT EXISTS sitzung (
    hash TEXT PRIMARY KEY,
    sub TEXT NOT NULL,
    bis TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS einstellung (name TEXT PRIMARY KEY, wert TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS zusatz (uid TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS eintrag (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT NOT NULL,
    art TEXT NOT NULL,
    titel TEXT NOT NULL,
    datum TEXT NOT NULL,
    wert TEXT NOT NULL,
    text TEXT NOT NULL,
    erledigt INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS eintrag_uid ON eintrag (uid);
CREATE TABLE IF NOT EXISTS beziehung (
    id INTEGER PRIMARY KEY,
    a TEXT NOT NULL,
    art TEXT NOT NULL,
    b TEXT NOT NULL,
    UNIQUE (a, art, b),
    CHECK (a <> b)
);
"""

# So steht im Verlauf, wer etwas geändert hat, wenn es kein Gerät und kein Schlüssel war.
# Übersetzt wird erst bei der Anzeige, vorhandene Einträge behalten diese Namen.
WEBOBERFLAECHE = "Weboberfläche"
KI = "KI (OAuth)"


def jetzt() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _hash(klartext: str) -> str:
    # Die Schlüssel sind zufällig und lang, ein langsames Passwortverfahren bringt hier nichts.
    return hashlib.sha256(klartext.encode()).hexdigest()


# Einzelne Angaben zu einer Person. Für jede gibt es eine Spalte, neue entstehen beim Start.
LEER = {
    "kennengelernt": "",
    "kennengelernt_am": "",
    "kennengelernt_ort": "",
    "kennengelernt_ueber": "",
    "essen": "",
    "geschlecht": "",
    "verstorben": False,
    "todestag": "",
    "uebersprungen": False,
}


def als_json(wert) -> str:
    return json.dumps(wert, ensure_ascii=False, sort_keys=True)


class Store:
    def __init__(self, ordner: Path):
        ordner.mkdir(parents=True, exist_ok=True)
        self.datei = ordner / "peoplebase.sqlite"
        with self.db() as db:
            db.executescript(SCHEMA)
            vorhanden = {z["name"] for z in db.execute("PRAGMA table_info(zusatz)")}
            for spalte, leer in LEER.items():
                if spalte not in vorhanden:
                    typ = (
                        "INTEGER NOT NULL DEFAULT 0" if isinstance(leer, bool) else "TEXT NOT NULL DEFAULT ''"
                    )
                    db.execute(f"ALTER TABLE zusatz ADD COLUMN {spalte} {typ}")
            gemerkt = db.execute("SELECT wert FROM einstellung WHERE name = 'sprache'").fetchone()
        sprache.waehlen(gemerkt["wert"] if gemerkt else sprache.STANDARD)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.datei, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def sprache_setzen(self, kuerzel: str) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO einstellung VALUES ('sprache', ?)", (kuerzel,))
        sprache.waehlen(kuerzel)

    # --- Schlüssel ---

    def schluessel_anlegen(self, name: str, art: str) -> str:
        """Legt einen Schlüssel an und gibt ihn einmalig im Klartext zurück."""
        if art == "dav":
            zeichen = "abcdefghijkmnpqrstuvwxyz23456789"  # ohne leicht verwechselbare
            klartext = "-".join("".join(secrets.choice(zeichen) for _ in range(5)) for _ in range(4))
        else:
            klartext = "pb_" + secrets.token_urlsafe(32)
        with self.db() as db:
            db.execute(
                "INSERT INTO schluessel (name, art, hash, angelegt) VALUES (?, ?, ?, ?)",
                (name, art, _hash(klartext), jetzt()),
            )
        return klartext

    def schluessel_pruefen(self, klartext: str, *arten: str) -> dict | None:
        with self.db() as db:
            zeile = db.execute(
                "SELECT * FROM schluessel WHERE hash = ? AND widerrufen IS NULL", (_hash(klartext),)
            ).fetchone()
            if zeile is None or zeile["art"] not in arten:
                return None
            vor_einer_stunde = (datetime.now(UTC) - timedelta(hours=1)).isoformat(timespec="seconds")
            if (zeile["zuletzt"] or "") < vor_einer_stunde:
                db.execute("UPDATE schluessel SET zuletzt = ? WHERE id = ?", (jetzt(), zeile["id"]))
            return dict(zeile)

    def schluessel(self) -> list[dict]:
        with self.db() as db:
            return [
                dict(z)
                for z in db.execute(
                    "SELECT id, name, art, angelegt, zuletzt FROM schluessel WHERE widerrufen IS NULL ORDER BY id"
                )
            ]

    def schluessel_widerrufen(self, nummer: int) -> None:
        with self.db() as db:
            db.execute("UPDATE schluessel SET widerrufen = ? WHERE id = ?", (jetzt(), nummer))

    # --- Sitzungen im Browser ---

    def sitzung_beginnen(self, sub: str, dauer: timedelta) -> str:
        klartext = secrets.token_urlsafe(32)
        with self.db() as db:
            db.execute("DELETE FROM sitzung WHERE bis < ?", (jetzt(),))
            bis = (datetime.now(UTC) + dauer).isoformat(timespec="seconds")
            db.execute("INSERT INTO sitzung VALUES (?, ?, ?)", (_hash(klartext), sub, bis))
        return klartext

    def sitzung(self, klartext: str) -> str | None:
        with self.db() as db:
            zeile = db.execute(
                "SELECT sub FROM sitzung WHERE hash = ? AND bis >= ?", (_hash(klartext), jetzt())
            ).fetchone()
            return zeile and zeile["sub"]

    def sitzung_beenden(self, klartext: str) -> None:
        with self.db() as db:
            db.execute("DELETE FROM sitzung WHERE hash = ?", (_hash(klartext),))

    # --- Zusatzangaben ---

    def zusatz(self) -> dict[str, dict]:
        with self.db() as db:
            return {
                z["uid"]: {f: type(leer)(z[f]) for f, leer in LEER.items()}
                for z in db.execute("SELECT * FROM zusatz")
            }

    def zusatz_setzen(self, uid: str, neu: dict, wer: str) -> None:
        alt = self.zusatz().get(uid, LEER)
        if alt == neu:
            return
        with self.db() as db:
            spalten = ("uid", *LEER)
            db.execute(
                f"INSERT OR REPLACE INTO zusatz ({', '.join(spalten)})"
                f" VALUES ({', '.join(':' + x for x in spalten)})",
                {"uid": uid, **neu},
            )
            self._merken(db, wer, "zusatz", uid, als_json(alt), als_json(neu))

    # --- Einträge ---

    def eintraege(self) -> list[dict]:
        with self.db() as db:
            return [self._eintrag(z) for z in db.execute("SELECT * FROM eintrag ORDER BY id")]

    @staticmethod
    def _eintrag(zeile) -> dict:
        return {**dict(zeile), "erledigt": bool(zeile["erledigt"])}

    def eintrag_setzen(self, neu: dict, wer: str) -> None:
        """Legt an oder ersetzt. Ohne `id` entsteht ein neuer Eintrag."""
        with self.db() as db:
            alt = db.execute("SELECT * FROM eintrag WHERE id = ?", (neu.get("id"),)).fetchone()
            alt = alt and self._eintrag(alt)
            if alt == neu:
                return
            nummer = db.execute(
                "INSERT OR REPLACE INTO eintrag (id, uid, art, titel, datum, wert, text, erledigt)"
                " VALUES (:id, :uid, :art, :titel, :datum, :wert, :text, :erledigt)",
                {"id": None, **neu},
            ).lastrowid
            nachher = als_json({**neu, "id": nummer})
            self._merken(db, wer, "eintrag", neu["uid"], als_json(alt) if alt else None, nachher)

    def eintrag_entfernen(self, nummer: int, wer: str) -> None:
        with self.db() as db:
            alt = db.execute("SELECT * FROM eintrag WHERE id = ?", (nummer,)).fetchone()
            if alt:
                db.execute("DELETE FROM eintrag WHERE id = ?", (nummer,))
                self._merken(db, wer, "eintrag", alt["uid"], als_json(self._eintrag(alt)), None)

    # --- Beziehungen ---

    def beziehungen(self) -> list[dict]:
        with self.db() as db:
            return [dict(z) for z in db.execute("SELECT * FROM beziehung ORDER BY id")]

    def beziehung_setzen(self, a: str, art: str, b: str, wer: str) -> None:
        with self.db() as db:
            neu = db.execute("INSERT OR IGNORE INTO beziehung (a, art, b) VALUES (?, ?, ?)", (a, art, b))
            if neu.rowcount:
                self._merken(db, wer, "beziehung", a, None, als_json({"a": a, "art": art, "b": b}))

    def beziehung_entfernen(self, a: str, art: str, b: str, wer: str) -> None:
        with self.db() as db:
            weg = db.execute("DELETE FROM beziehung WHERE a = ? AND art = ? AND b = ?", (a, art, b))
            if weg.rowcount:
                self._merken(db, wer, "beziehung", a, als_json({"a": a, "art": art, "b": b}), None)

    # --- Verlauf ---

    @staticmethod
    def _merken(db, wer: str, art: str, uid: str, vorher: str | None, nachher: str | None) -> None:
        db.execute(
            "INSERT INTO verlauf (zeit, wer, art, uid, vorher, nachher) VALUES (?, ?, ?, ?, ?, ?)",
            (jetzt(), wer, art, uid, vorher, nachher),
        )

    def merken(self, wer: str, art: str, uid: str, vorher: str | None, nachher: str | None) -> None:
        with self.db() as db:
            self._merken(db, wer, art, uid, vorher, nachher)

    def verlauf(self, uid: str | None = None, anzahl: int = 100) -> list[dict]:
        """Änderungen, neueste zuerst. Beziehungen gehören zu beiden Personen."""
        wo, werte = "", []
        if uid:
            wo = "WHERE uid = ? OR (art = 'beziehung' AND json_extract(coalesce(vorher, nachher), '$.b') = ?)"
            werte = [uid, uid]
        with self.db() as db:
            return [
                dict(z)
                for z in db.execute(f"SELECT * FROM verlauf {wo} ORDER BY id DESC LIMIT ?", [*werte, anzahl])
            ]

    def angelegt(self) -> dict[str, dict]:
        """Wann und von wem jeder Kontakt zuletzt angelegt wurde."""
        with self.db() as db:
            return {
                z["uid"]: {"seit": z["zeit"], "von": z["wer"], "nummer": z["id"]}
                for z in db.execute(
                    "SELECT * FROM verlauf WHERE art = 'kontakt' AND vorher IS NULL ORDER BY id"
                )
            }

    def verlaufseintrag(self, nummer: int) -> dict | None:
        with self.db() as db:
            zeile = db.execute("SELECT * FROM verlauf WHERE id = ?", (nummer,)).fetchone()
            return dict(zeile) if zeile else None
