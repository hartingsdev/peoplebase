"""SQLite store for everything that doesn't belong in a vCard."""

import hashlib
import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import i18n

TIMEZONE = ZoneInfo("Europe/Berlin")
SCHEMA = """
CREATE TABLE IF NOT EXISTS access_key (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('dav', 'api', 'api-read')),
    hash TEXT NOT NULL UNIQUE,
    created TEXT NOT NULL,
    last_used TEXT,
    revoked TEXT,
    expires TEXT, -- empty: no end
    valid_days INTEGER
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY,
    time TEXT NOT NULL,
    actor TEXT NOT NULL,
    kind TEXT NOT NULL,
    uid TEXT NOT NULL,
    before TEXT,
    after TEXT
);
CREATE INDEX IF NOT EXISTS history_uid ON history (uid);
CREATE TABLE IF NOT EXISTS session (
    hash TEXT PRIMARY KEY,
    sub TEXT NOT NULL,
    expires TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS setting (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS extras (uid TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS entry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    date TEXT NOT NULL,
    value TEXT NOT NULL,
    text TEXT NOT NULL,
    done INTEGER NOT NULL,
    people TEXT NOT NULL DEFAULT '[]', -- who else it belongs to, as JSON
    place TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS entry_uid ON entry (uid);
CREATE TABLE IF NOT EXISTS relationship (
    id INTEGER PRIMARY KEY,
    a TEXT NOT NULL,
    kind TEXT NOT NULL,
    b TEXT NOT NULL,
    since TEXT NOT NULL DEFAULT '',
    until TEXT NOT NULL DEFAULT '',
    UNIQUE (a, kind, b),
    CHECK (a <> b)
);
"""

# Who changed something, for the history, if it was neither a device nor a key.
# Translated only when shown.
BROWSER = "Browser"
AI = "AI (OAuth)"


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _days_from_now(days: int | None) -> str | None:
    """The end of the day in so many days, so that access never stops in the middle of one."""
    if not days:
        return None
    end = (datetime.now(TIMEZONE) + timedelta(days=days)).replace(hour=23, minute=59, second=59)
    return end.astimezone(UTC).isoformat(timespec="seconds")


def _hash(secret: str) -> str:
    # The keys are random and long, so a slow password hash wouldn't help.
    return hashlib.sha256(secret.encode()).hexdigest()


# Single details about a person. Each one has a column, new ones are added at start.
NO_EXTRAS = {
    "how_met": "",
    "met_on": "",
    "met_place": "",
    "met_through": "",
    "food": "",
    "gender": "",
    "deceased": False,
    "death_date": "",
    "skipped": False,
}


def to_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class Store:
    def __init__(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.file = folder / "peoplebase.sqlite"
        with self.db() as db:
            db.executescript(SCHEMA)
            existing = {z["name"] for z in db.execute("PRAGMA table_info(extras)")}
            for column, default in NO_EXTRAS.items():
                if column not in existing:
                    column_type = (
                        "INTEGER NOT NULL DEFAULT 0"
                        if isinstance(default, bool)
                        else "TEXT NOT NULL DEFAULT ''"
                    )
                    db.execute(f"ALTER TABLE extras ADD COLUMN {column} {column_type}")
            keys = {z["name"] for z in db.execute("PRAGMA table_info(access_key)")}
            for column, column_type in (("expires", "TEXT"), ("valid_days", "INTEGER")):
                if column not in keys:
                    db.execute(f"ALTER TABLE access_key ADD COLUMN {column} {column_type}")
            if "people" not in {z["name"] for z in db.execute("PRAGMA table_info(entry)")}:
                db.execute("ALTER TABLE entry ADD COLUMN people TEXT NOT NULL DEFAULT '[]'")
            self._add_period_and_place(db)
            saved = db.execute("SELECT value FROM setting WHERE name = 'language'").fetchone()
        i18n.select_language(saved["value"] if saved else i18n.DEFAULT)

    @staticmethod
    def _add_period_and_place(db) -> None:
        """For databases from before relationships had a period and moments a place."""
        for table, column in (("relationship", "since"), ("relationship", "until"), ("entry", "place")):
            if column not in {z["name"] for z in db.execute(f"PRAGMA table_info({table})")}:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.file, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def set_language(self, code: str) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO setting VALUES ('language', ?)", (code,))
        i18n.select_language(code)

    def me(self) -> str:
        """The UID of the contact that is the owner, or nothing."""
        with self.db() as db:
            row = db.execute("SELECT value FROM setting WHERE name = 'me'").fetchone()
            return row["value"] if row else ""

    def set_me(self, uid: str) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO setting VALUES ('me', ?)", (uid,))

    # --- Keys ---

    @staticmethod
    def _secret(kind: str) -> str:
        if kind == "dav":
            alphabet = "abcdefghijkmnpqrstuvwxyz23456789"  # without characters that are easily mixed up
            return "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(4))
        return "pb_" + secrets.token_urlsafe(32)

    def create_key(self, name: str, kind: str, valid_days: int | None = None) -> str:
        """Creates a key and returns it in plain text, only this once."""
        secret = self._secret(kind)
        with self.db() as db:
            db.execute(
                "INSERT INTO access_key (name, kind, hash, created, expires, valid_days) VALUES (?, ?, ?, ?, ?, ?)",
                (name, kind, _hash(secret), now(), _days_from_now(valid_days), valid_days),
            )
        return secret

    def renew_key(self, number: int, valid_days: int | None) -> dict | None:
        """A new secret for the same access. The old one is worthless from now on."""
        with self.db() as db:
            key = db.execute(
                "SELECT name, kind FROM access_key WHERE id = ? AND revoked IS NULL", (number,)
            ).fetchone()
            if key is None:
                return None
            secret = self._secret(key["kind"])
            db.execute(
                "UPDATE access_key SET hash = ?, created = ?, last_used = NULL, expires = ?, valid_days = ?"
                " WHERE id = ?",
                (_hash(secret), now(), _days_from_now(valid_days), valid_days, number),
            )
            return {**dict(key), "secret": secret}

    def check_key(self, secret: str, *kinds: str) -> dict | None:
        with self.db() as db:
            row = db.execute(
                "SELECT * FROM access_key WHERE hash = ? AND revoked IS NULL", (_hash(secret),)
            ).fetchone()
            if row is None or row["kind"] not in kinds or (row["expires"] and row["expires"] <= now()):
                return None
            an_hour_ago = (datetime.now(UTC) - timedelta(hours=1)).isoformat(timespec="seconds")
            if (row["last_used"] or "") < an_hour_ago:
                db.execute("UPDATE access_key SET last_used = ? WHERE id = ?", (now(), row["id"]))
            return dict(row)

    def list_keys(self) -> list[dict]:
        with self.db() as db:
            return [
                dict(z)
                for z in db.execute(
                    "SELECT id, name, kind, created, last_used, expires, valid_days FROM access_key"
                    " WHERE revoked IS NULL ORDER BY id"
                )
            ]

    def revoke_key(self, number: int) -> None:
        with self.db() as db:
            db.execute("UPDATE access_key SET revoked = ? WHERE id = ?", (now(), number))

    # --- Browser sessions ---

    def start_session(self, sub: str, duration: timedelta) -> str:
        secret = secrets.token_urlsafe(32)
        with self.db() as db:
            db.execute("DELETE FROM session WHERE expires < ?", (now(),))
            expires = (datetime.now(UTC) + duration).isoformat(timespec="seconds")
            db.execute("INSERT INTO session VALUES (?, ?, ?)", (_hash(secret), sub, expires))
        return secret

    def session_subject(self, secret: str) -> str | None:
        with self.db() as db:
            row = db.execute(
                "SELECT sub FROM session WHERE hash = ? AND expires >= ?", (_hash(secret), now())
            ).fetchone()
            return row and row["sub"]

    def end_session(self, secret: str) -> None:
        with self.db() as db:
            db.execute("DELETE FROM session WHERE hash = ?", (_hash(secret),))

    # --- Extras ---

    def extras(self) -> dict[str, dict]:
        with self.db() as db:
            return {
                z["uid"]: {f: type(default)(z[f]) for f, default in NO_EXTRAS.items()}
                for z in db.execute("SELECT * FROM extras")
            }

    def set_extras(self, uid: str, new: dict, actor: str) -> None:
        old = self.extras().get(uid, NO_EXTRAS)
        if old == new:
            return
        with self.db() as db:
            columns = ("uid", *NO_EXTRAS)
            db.execute(
                f"INSERT OR REPLACE INTO extras ({', '.join(columns)})"
                f" VALUES ({', '.join(':' + x for x in columns)})",
                {"uid": uid, **new},
            )
            self._record(db, actor, "extras", uid, to_json(old), to_json(new))

    # --- Entries ---

    def entries(self) -> list[dict]:
        with self.db() as db:
            return [self._entry(z) for z in db.execute("SELECT * FROM entry ORDER BY id")]

    @staticmethod
    def _entry(row) -> dict:
        return {**dict(row), "done": bool(row["done"]), "people": json.loads(row["people"])}

    def set_entry(self, new: dict, actor: str) -> None:
        """Adds or replaces. Without an `id` a new entry is created."""
        new = {"people": [], "place": "", **new}  # older entries in the history don't have them
        with self.db() as db:
            old = db.execute("SELECT * FROM entry WHERE id = ?", (new.get("id"),)).fetchone()
            old = old and self._entry(old)
            if old == new:
                return
            number = db.execute(
                "INSERT OR REPLACE INTO entry (id, uid, kind, title, date, value, text, done, people, place)"
                " VALUES (:id, :uid, :kind, :title, :date, :value, :text, :done, :people, :place)",
                {"id": None, **new, "people": to_json(new["people"])},
            ).lastrowid
            after = to_json({**new, "id": number})
            self._record(db, actor, "entry", new["uid"], to_json(old) if old else None, after)

    def remove_entry(self, number: int, actor: str) -> None:
        with self.db() as db:
            old = db.execute("SELECT * FROM entry WHERE id = ?", (number,)).fetchone()
            if old:
                db.execute("DELETE FROM entry WHERE id = ?", (number,))
                self._record(db, actor, "entry", old["uid"], to_json(self._entry(old)), None)

    # --- Relationships ---

    def relationships(self) -> list[dict]:
        with self.db() as db:
            return [dict(z) for z in db.execute("SELECT * FROM relationship ORDER BY id")]

    def set_relationship(
        self, a: str, kind: str, b: str, actor: str, since: str = "", until: str = ""
    ) -> None:
        """Adds a relationship, or changes the period of an existing one."""
        new = {"a": a, "kind": kind, "b": b, "since": since, "until": until}
        with self.db() as db:
            old = self._relationship(db, a, kind, b)
            if old == new:
                return
            db.execute(
                "INSERT INTO relationship (a, kind, b, since, until) VALUES (:a, :kind, :b, :since, :until)"
                " ON CONFLICT (a, kind, b) DO UPDATE SET since = :since, until = :until",
                new,
            )
            self._record(db, actor, "relationship", a, to_json(old) if old else None, to_json(new))

    def remove_relationship(self, a: str, kind: str, b: str, actor: str) -> None:
        with self.db() as db:
            if old := self._relationship(db, a, kind, b):
                db.execute("DELETE FROM relationship WHERE a = ? AND kind = ? AND b = ?", (a, kind, b))
                self._record(db, actor, "relationship", a, to_json(old), None)

    @staticmethod
    def _relationship(db, a: str, kind: str, b: str) -> dict | None:
        row = db.execute(
            "SELECT a, kind, b, since, until FROM relationship WHERE a = ? AND kind = ? AND b = ?",
            (a, kind, b),
        ).fetchone()
        return row and dict(row)

    # --- History ---

    @staticmethod
    def _record(db, actor: str, kind: str, uid: str, before: str | None, after: str | None) -> None:
        db.execute(
            "INSERT INTO history (time, actor, kind, uid, before, after) VALUES (?, ?, ?, ?, ?, ?)",
            (now(), actor, kind, uid, before, after),
        )

    def record(self, actor: str, kind: str, uid: str, before: str | None, after: str | None) -> None:
        with self.db() as db:
            self._record(db, actor, kind, uid, before, after)

    def history(self, uid: str | None = None, limit: int = 100) -> list[dict]:
        """Changes, newest first. Relationships belong to both people, moments to everyone who was there."""
        where, values = "", []
        if uid:
            where = (
                "WHERE uid = ? OR (kind = 'relationship' AND json_extract(coalesce(before, after), '$.b') = ?)"
                " OR (kind = 'entry' AND (json_extract(before, '$.uid') = ? OR EXISTS ("
                "SELECT 1 FROM json_each(coalesce(before, '{}'), '$.people') WHERE value = ?"
                " UNION SELECT 1 FROM json_each(coalesce(after, '{}'), '$.people') WHERE value = ?)))"
            )
            values = [uid] * 5
        with self.db() as db:
            return [
                dict(z)
                for z in db.execute(
                    f"SELECT * FROM history {where} ORDER BY id DESC LIMIT ?", [*values, limit]
                )
            ]

    def created(self) -> dict[str, dict]:
        """When and by whom each contact was last created."""
        with self.db() as db:
            return {
                z["uid"]: {"since": z["time"], "by": z["actor"], "number": z["id"]}
                for z in db.execute(
                    "SELECT * FROM history WHERE kind = 'contact' AND before IS NULL ORDER BY id"
                )
            }

    def history_entry(self, number: int) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM history WHERE id = ?", (number,)).fetchone()
            return dict(row) if row else None
