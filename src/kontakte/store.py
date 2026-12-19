"""SQLite-Speicher für alles, was nicht in eine vCard gehört."""

import hashlib
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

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
"""


def jetzt() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _hash(klartext: str) -> str:
    # Die Schlüssel sind zufällig und lang, ein langsames Passwortverfahren bringt hier nichts.
    return hashlib.sha256(klartext.encode()).hexdigest()


class Store:
    def __init__(self, ordner: Path):
        ordner.mkdir(parents=True, exist_ok=True)
        self.datei = ordner / "kontakte.sqlite"
        with self.db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.datei, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # --- Schlüssel ---

    def schluessel_anlegen(self, name: str, art: str) -> str:
        """Legt einen Schlüssel an und gibt ihn einmalig im Klartext zurück."""
        if art == "dav":
            zeichen = "abcdefghijkmnpqrstuvwxyz23456789"  # ohne leicht verwechselbare
            klartext = "-".join("".join(secrets.choice(zeichen) for _ in range(5)) for _ in range(4))
        else:
            klartext = "kt_" + secrets.token_urlsafe(32)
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

    # --- Verlauf ---

    def merken(self, wer: str, art: str, uid: str, vorher: str | None, nachher: str | None, db=None) -> None:
        werte = (jetzt(), wer, art, uid, vorher, nachher)
        sql = "INSERT INTO verlauf (zeit, wer, art, uid, vorher, nachher) VALUES (?, ?, ?, ?, ?, ?)"
        if db is not None:
            db.execute(sql, werte)
        else:
            with self.db() as eigene:
                eigene.execute(sql, werte)

    def verlauf(self, uid: str | None = None, anzahl: int = 100) -> list[dict]:
        """Änderungen, neueste zuerst."""
        wo, werte = ("WHERE uid = ?", [uid]) if uid else ("", [])
        with self.db() as db:
            return [
                dict(z)
                for z in db.execute(f"SELECT * FROM verlauf {wo} ORDER BY id DESC LIMIT ?", [*werte, anzahl])
            ]
