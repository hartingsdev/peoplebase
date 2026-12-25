"""SQLite store for everything that doesn't belong in a vCard."""

import hashlib
import json
import secrets
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import i18n, presence, schema, whats_new
from .appearance import select_theme
from .dates import TIMEZONE
from .entries import participants, without
from .photo_archive import SIDES, keep_only_current, remove_unused, store_photos, with_photos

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


# Single details about a person. Each one has a column, a new one needs a step in schema.py.
NO_EXTRAS = {
    "born": "",  # a birthday without a day. The service shows it as the birthday if the card has none
    "how_met": "",
    "met_on": "",
    "met_place": "",
    "met_through": "",
    "food": "",
    "gender": "",
    "deceased": False,
    "death_date": "",
    "death_yearly": False,
    "skipped": False,
    "on_devices": "",  # "", "always" or "never", see presence.py
    "no_birthday_event": False,
    "archived": False,
    "no_relationship": False,
}


def _compact(relationship) -> dict:
    """Without an empty `custom_label`: the history from before there were labels has none, and undoing
    compares it with what is stored."""
    return {f: w for f, w in dict(relationship).items() if f != "custom_label" or w}


# Entries in the history from before these fields existed don't have them.
ADDED_LATER = {"people": [], "place": "", "yearly": False}


def to_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


@dataclass(frozen=True)
class Change:
    """One change inside an action, the way the history stores it. None means that it doesn't exist."""

    kind: str  # contact, extras, entry, relationship, me or distinct
    uid: str
    before: str | None
    after: str | None


MAP_CHOICES = ("ask", "openstreetmap", "google", "apple")  # where the map button of a contact leads


# How many days before a date the calendar on the devices can announce it, 0 is the day itself.
REMINDER_CHOICES = (14, 7, 3, 1, 0)
DEFAULT_REMINDERS = (7, 0)


class Store:
    def __init__(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.file = folder / "peoplebase.sqlite"
        schema.upgrade(self.file)
        self.language = self._setting("language") or i18n.DEFAULT
        self.name = self._setting("name")  # what the identity provider calls the owner
        self.username = self._setting("username") or "me"  # for setting up devices, they ask for one
        self.map_service = self._setting("map_service") or "ask"
        self.reminders = self._reminders()
        self.theme = self._setting("theme")
        i18n.select_language(self.language)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.file, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            # What is deleted is overwritten too, instead of staying readable in the file.
            db.execute("PRAGMA secure_delete = ON")
            with db:
                yield db
        finally:
            db.close()

    def _setting(self, name: str) -> str:
        with self.db() as db:
            row = db.execute("SELECT value FROM setting WHERE name = ?", (name,)).fetchone()
            return row["value"] if row else ""

    def picture(self, shape: str) -> str:
        """The finished picture of the network as a browser worked it out. It holds no names."""
        return self._setting(f"picture_{shape}")

    def set_picture(self, shape: str, value: str) -> None:
        self._set(f"picture_{shape}", value)

    def _set(self, name: str, value: str) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO setting VALUES (?, ?)", (name, value))

    def set_language(self, code: str) -> None:
        self._set("language", code)
        self.language = code
        i18n.select_language(code)

    def set_theme(self, theme: str) -> None:
        self._set("theme", theme)
        self.theme = theme
        select_theme(theme)

    def has_news(self) -> bool:
        """Whether this account hasn't opened "What's new" since the newest notes arrived."""
        return self._setting("news_seen") != whats_new.NOTES[0][0]

    def see_news(self, version: str | None = None) -> None:
        self._set("news_seen", whats_new.NOTES[0][0] if version is None else version)

    def set_name(self, name: str) -> None:
        self._set("name", name)
        self.name = name

    def set_username(self, username: str) -> None:
        self._set("username", username)
        self.username = username

    def set_map_service(self, name: str) -> None:
        self._set("map_service", name)
        self.map_service = name

    def _reminders(self) -> tuple[int, ...]:
        stored = self._setting("reminders")
        if not stored:  # never chosen, which is something else than none
            return DEFAULT_REMINDERS
        return tuple(json.loads(stored))

    def set_reminders(self, days: tuple[int, ...]) -> None:
        self._set("reminders", to_json(days))
        self.reminders = days

    def me(self) -> str:
        """The UID of the contact that is the owner, or nothing."""
        return self._setting("me")

    def set_me(self, uid: str) -> None:
        self._set("me", uid)

    # --- Which contacts go to the devices ---

    def device_rules(self) -> tuple[str, ...]:
        circles = json.loads(self._setting("device_circles") or "[]")
        return (*self._setting("device_rules").split(), *(presence.CIRCLE + name for name in circles))

    def set_device_rules(self, rules: tuple[str, ...]) -> None:
        # The names of circles may contain spaces, so they are kept apart.
        circles = presence.chosen_circles(rules)
        self._set("device_rules", " ".join(r for r in rules if not r.startswith(presence.CIRCLE)))
        self._set("device_circles", json.dumps(circles))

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
            self._put_extras(db, uid, new)
            self._record(db, actor, "extras", uid, to_json(old), to_json(new))

    @staticmethod
    def _put_extras(db, uid: str, new: dict) -> None:
        columns = ("uid", *NO_EXTRAS)
        db.execute(
            f"INSERT OR REPLACE INTO extras ({', '.join(columns)})"
            f" VALUES ({', '.join(':' + x for x in columns)})",
            {"uid": uid, **new},
        )

    # --- Entries ---

    def entries(self) -> list[dict]:
        with self.db() as db:
            return [self._entry(z) for z in db.execute("SELECT * FROM entry ORDER BY id")]

    @staticmethod
    def _entry(row) -> dict:
        flags = {f: bool(row[f]) for f in ("done", "yearly")}
        return {**dict(row), **flags, "people": json.loads(row["people"])}

    def set_entry(self, new: dict, actor: str) -> None:
        """Adds or replaces. Without an `id` a new entry is created."""
        new = {**ADDED_LATER, **new}
        with self.db() as db:
            old = db.execute("SELECT * FROM entry WHERE id = ?", (new.get("id"),)).fetchone()
            old = old and self._entry(old)
            if old == new:
                return
            number = self._put_entry(db, new)
            after = to_json({**new, "id": number})
            self._record(db, actor, "entry", new["uid"], to_json(old) if old else None, after)

    @staticmethod
    def _put_entry(db, new: dict) -> int:
        return db.execute(
            "INSERT OR REPLACE INTO entry (id, uid, kind, title, date, value, text, done, yearly, people, place)"
            " VALUES (:id, :uid, :kind, :title, :date, :value, :text, :done, :yearly, :people, :place)",
            {"id": None, **ADDED_LATER, **new, "people": to_json(new.get("people", []))},
        ).lastrowid

    def remove_entry(self, number: int, actor: str) -> None:
        with self.db() as db:
            old = db.execute("SELECT * FROM entry WHERE id = ?", (number,)).fetchone()
            if old:
                db.execute("DELETE FROM entry WHERE id = ?", (number,))
                self._record(db, actor, "entry", old["uid"], to_json(self._entry(old)), None)

    # --- Relationships ---

    def relationships(self) -> list[dict]:
        with self.db() as db:
            return [_compact(z) for z in db.execute("SELECT * FROM relationship ORDER BY id")]

    def set_relationship(
        self,
        a: str,
        kind: str,
        b: str,
        actor: str,
        since: str = "",
        until: str = "",
        custom_label: str = "",
    ) -> None:
        """Adds a relationship, or changes the details of an existing one."""
        values = {"a": a, "kind": kind, "b": b, "since": since, "until": until, "custom_label": custom_label}
        new = _compact(values)
        with self.db() as db:
            old = self._relationship(db, a, kind, b)
            if old == new:
                return
            self._put_relationship(db, new)
            self._record(db, actor, "relationship", a, to_json(old) if old else None, to_json(new))

    @staticmethod
    def _put_relationship(db, new: dict) -> None:
        db.execute(
            "INSERT INTO relationship (a, kind, b, since, until, custom_label)"
            " VALUES (:a, :kind, :b, :since, :until, :custom_label)"
            " ON CONFLICT (a, kind, b) DO UPDATE"
            " SET since = :since, until = :until, custom_label = :custom_label",
            {"since": "", "until": "", "custom_label": "", **new},
        )

    def replace_relationship(self, old: dict, new: dict, actor: str) -> bool:
        """Changes the kind, as one change. The number stays. False if `old` isn't there any more or
        `new` already is."""
        with self.db() as db:
            stored = self._relationship(db, old["a"], old["kind"], old["b"])
            if not stored or self._relationship(db, new["a"], new["kind"], new["b"]):
                return False
            new = _compact({f: w for f, w in new.items() if f != "id"})
            db.execute(
                "UPDATE relationship SET a = :a, kind = :kind, b = :b, since = :since, until = :until,"
                " custom_label = :custom_label WHERE a = :old_a AND kind = :old_kind AND b = :old_b",
                {"custom_label": "", **new, **{f"old_{f}": stored[f] for f in ("a", "kind", "b")}},
            )
            self._record(db, actor, "relationship", new["a"], to_json(stored), to_json(new))
            return True

    def remove_relationship(self, a: str, kind: str, b: str, actor: str) -> None:
        with self.db() as db:
            if old := self._relationship(db, a, kind, b):
                db.execute("DELETE FROM relationship WHERE a = ? AND kind = ? AND b = ?", (a, kind, b))
                self._record(db, actor, "relationship", a, to_json(old), None)

    @staticmethod
    def _relationship(db, a: str, kind: str, b: str) -> dict | None:
        row = db.execute(
            "SELECT a, kind, b, since, until, custom_label FROM relationship"
            " WHERE a = ? AND kind = ? AND b = ?",
            (a, kind, b),
        ).fetchone()
        return row and _compact(row)

    # --- Not the same person ---

    def distinct(self) -> set[tuple[str, str]]:
        with self.db() as db:
            return {tuple(z) for z in db.execute("SELECT a, b FROM distinct_pair")}

    def set_distinct(self, a: str, b: str) -> None:
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO distinct_pair VALUES (?, ?)", sorted((a, b)))

    # --- Actions: several changes that belong together ---
    # The database takes all of them at once, the cards in their files can only follow one by one. So
    # the history is written first, cards included, and the action is open until every card is as it
    # says. Whatever an interruption leaves open is completed later, see `ContactService._finish`.

    def begin(self, kind: str, details: dict, changes: list[Change], actor: str) -> int:
        """Makes all changes except those to cards. Returns the number in the history that undoes them."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if any(c.kind != "contact" and not self._is(db, c, c.before) for c in changes):
                raise RuntimeError("Something else changed at the same time")
            action = db.execute(
                "INSERT INTO action (kind, details) VALUES (?, ?)", (kind, to_json(details))
            ).lastrowid
            for c in changes:
                self._put(db, c)
                number = self._record(db, actor, c.kind, c.uid, c.before, c.after, action)
            return number

    def _put(self, db, c: Change) -> None:
        new, value = c.after is not None, json.loads(c.after or c.before) if c.kind != "contact" else None
        if c.kind == "extras":
            self._put_extras(db, c.uid, {**NO_EXTRAS, **value})
        elif c.kind == "entry" and new:
            self._put_entry(db, value)
        elif c.kind == "entry":
            db.execute("DELETE FROM entry WHERE id = ?", (value["id"],))
        elif c.kind == "relationship" and new:
            self._put_relationship(db, value)
        elif c.kind == "relationship":
            db.execute("DELETE FROM relationship WHERE a = :a AND kind = :kind AND b = :b", value)
        elif c.kind == "distinct" and new:
            db.execute("INSERT OR IGNORE INTO distinct_pair VALUES (?, ?)", value)
        elif c.kind == "distinct":
            db.execute("DELETE FROM distinct_pair WHERE a = ? AND b = ?", value)
        elif c.kind == "me":
            db.execute("INSERT OR REPLACE INTO setting VALUES ('me', ?)", (value,))

    def _is(self, db, c: Change, expected: str | None) -> bool:
        """Whether what `c` is about looks like this at the moment. Cards aren't here."""
        value = json.loads(c.after or c.before)
        if c.kind == "extras":
            row = db.execute("SELECT * FROM extras WHERE uid = ?", (c.uid,)).fetchone()
            stored = {f: type(w)(row[f]) if row else w for f, w in NO_EXTRAS.items()}
            return stored == {**NO_EXTRAS, **json.loads(expected)}
        if c.kind == "entry":
            row = db.execute("SELECT * FROM entry WHERE id = ?", (value["id"],)).fetchone()
            stored = row and self._entry(row)
        elif c.kind == "relationship":
            stored = self._relationship(db, value["a"], value["kind"], value["b"])
        elif c.kind == "distinct":
            row = db.execute("SELECT a, b FROM distinct_pair WHERE a = ? AND b = ?", value).fetchone()
            stored = row and list(row)
        else:
            row = db.execute("SELECT value FROM setting WHERE name = 'me'").fetchone()
            stored = row["value"] if row else ""
        if expected is None:
            return stored is None
        expected = json.loads(expected)
        return stored == ({**ADDED_LATER, **expected} if c.kind == "entry" else expected)

    def action(self, number: int) -> tuple[dict, list[Change]]:
        """What an action is, and its changes in the order they were made."""
        with self.db() as db:
            action = db.execute("SELECT * FROM action WHERE id = ?", (number,)).fetchone()
            rows = db.execute("SELECT * FROM history WHERE action = ? ORDER BY id", (number,)).fetchall()
            changes = [Change(*(z[f] for f in ("kind", "uid", *SIDES))) for z in with_photos(db, rows)]
            return {**dict(action), "details": json.loads(action["details"])}, changes

    def actions(self) -> dict[int, dict]:
        with self.db() as db:
            rows = db.execute("SELECT * FROM action ORDER BY id").fetchall()
            return {z["id"]: {**dict(z), "details": json.loads(z["details"])} for z in rows}

    def changed_since(self, changes: list[Change]) -> list[Change]:
        with self.db() as db:
            return [c for c in changes if c.kind != "contact" and not self._is(db, c, c.after)]

    def finish(self, number: int) -> None:
        with self.db() as db:
            db.execute("UPDATE action SET done = 1 WHERE id = ?", (number,))

    # --- History ---

    @staticmethod
    def _record(
        db, actor: str, kind: str, uid: str, before: str | None, after: str | None, action: int | None = None
    ) -> int:
        number = db.execute(
            "INSERT INTO history (time, actor, kind, uid, action) VALUES (?, ?, ?, ?, ?)",
            (now(), actor, kind, uid, action),
        ).lastrowid
        if kind == "contact":
            before, after = (store_photos(db, number, *x) for x in zip(SIDES, (before, after), strict=True))
        db.execute("UPDATE history SET before = ?, after = ? WHERE id = ?", (before, after, number))
        if kind == "contact":
            keep_only_current(db)
        return number

    def last_change(self) -> str | None:
        with self.db() as db:
            return db.execute("SELECT max(time) FROM history").fetchone()[0]

    def record(self, actor: str, kind: str, uid: str, before: str | None, after: str | None) -> None:
        with self.db() as db:
            self._record(db, actor, kind, uid, before, after)

    def history(self, uid: str | None = None, limit: int = 100, before: int | None = None) -> list[dict]:
        """Changes, newest first. Relationships belong to both people, moments to everyone who was there.
        Of an action there is only the last change. `before`: only older than this number, for the next page."""
        where, values = "", []
        if uid:
            where = (
                "WHERE uid = ? OR (kind = 'relationship' AND json_extract(coalesce(after, before), '$.b') = ?)"
                " OR (kind = 'entry' AND (json_extract(before, '$.uid') = ? OR EXISTS ("
                "SELECT 1 FROM json_each(coalesce(before, '{}'), '$.people') WHERE value = ?"
                " UNION SELECT 1 FROM json_each(coalesce(after, '{}'), '$.people') WHERE value = ?)))"
                " OR (kind = 'distinct'"
                " AND EXISTS (SELECT 1 FROM json_each(coalesce(before, after)) WHERE value = ?))"
            )
            values = [uid] * 6
        with self.db() as db:
            rows = db.execute(
                "SELECT * FROM history WHERE id IN (SELECT max(id) FROM history WHERE coalesce(action, -id)"
                f" IN (SELECT coalesce(action, -id) FROM history {where}) GROUP BY coalesce(action, -id))"
                " AND id < ? ORDER BY id DESC LIMIT ?",
                [*values, before or 2**62, limit],
            )
            return with_photos(db, rows.fetchall())

    def rows_of(self, actions: list[int]) -> dict[int, list[dict]]:
        """All changes of these actions, in the order they were made."""
        result = {}
        with self.db() as db:
            for number in actions:
                rows = db.execute("SELECT * FROM history WHERE action = ? ORDER BY id", (number,)).fetchall()
                result[number] = with_photos(db, rows)
        return result

    def created(self) -> dict[str, dict]:
        """When and by whom each contact was last created. Undoing an action creates nobody."""
        with self.db() as db:
            return {
                z["uid"]: {"since": z["time"], "by": z["actor"], "number": z["id"]}
                for z in db.execute(
                    "SELECT id, uid, time, actor FROM history"
                    " WHERE kind = 'contact' AND before IS NULL AND action IS NULL ORDER BY id"
                )
            }

    def deleted(self) -> list[dict]:
        """The last change of every contact that was deleted, the newest first. Without photos."""
        with self.db() as db:
            rows = db.execute(
                "SELECT id, uid, time, before FROM history WHERE after IS NULL AND id IN"
                " (SELECT max(id) FROM history WHERE kind = 'contact' GROUP BY uid) ORDER BY id DESC"
            )
            return [dict(z) for z in rows]

    def erase(self, uid: str) -> None:
        """Removes every trace of a person. What belongs to others too stays, without them."""
        with self.db() as db:
            db.execute("DELETE FROM extras WHERE uid = ?", (uid,))
            db.execute("UPDATE extras SET met_through = '' WHERE met_through = ?", (uid,))
            db.execute("DELETE FROM relationship WHERE ? IN (a, b)", (uid,))
            db.execute("DELETE FROM setting WHERE name = 'me' AND value = ?", (uid,))
            db.execute("DELETE FROM distinct_pair WHERE ? IN (a, b)", (uid,))
            db.execute("DELETE FROM sync_conflict WHERE uid = ?", (uid,))
            for e in map(self._entry, db.execute("SELECT * FROM entry").fetchall()):
                if uid not in participants(e):
                    continue
                if rest := without(e, uid):
                    values = (rest["uid"], to_json(rest["people"]), e["id"])
                    db.execute("UPDATE entry SET uid = ?, people = ? WHERE id = ?", values)
                else:
                    db.execute("DELETE FROM entry WHERE id = ?", (e["id"],))
            self._erase_from_history(db, uid)
        with self.db() as db:
            db.execute("VACUUM")  # Pages that were reorganised earlier can still hold old content.

    @staticmethod
    def _erase_from_history(db, uid: str) -> None:
        # An action about them can't be undone any more. What it changed for others stays in the
        # history as single changes.
        for action in db.execute("SELECT id, details FROM action").fetchall():
            details = json.loads(action["details"])
            if uid in (details.get("keep"), details.get("other")):
                db.execute("DELETE FROM action WHERE id = ?", (action["id"],))
                db.execute(
                    "DELETE FROM history WHERE action = ? AND kind IN ('me', 'distinct')", (action["id"],)
                )
                db.execute("UPDATE history SET action = NULL WHERE action = ?", (action["id"],))
        db.execute(
            "DELETE FROM history WHERE kind = 'distinct'"
            " AND EXISTS (SELECT 1 FROM json_each(coalesce(before, after)) WHERE value = ?)",
            (uid,),
        )
        db.execute("DELETE FROM history WHERE uid = ? AND kind NOT IN ('entry', 'distinct')", (uid,))
        db.execute(
            "DELETE FROM history WHERE kind = 'relationship'"
            " AND json_extract(coalesce(after, before), '$.b') = ?",
            (uid,),
        )
        for row in db.execute("SELECT * FROM history WHERE kind IN ('entry', 'extras')").fetchall():
            sides = [json.loads(row[side]) if row[side] else None for side in SIDES]
            if row["kind"] == "entry":
                if not any(uid in participants(e) for e in sides if e):
                    continue
                before, after = (e and without(e, uid) for e in sides)
                owner = (after or before or {}).get("uid")
            else:
                if not any(e.get("met_through") == uid for e in sides):
                    continue
                before, after = (
                    {**e, "met_through": ""} if e.get("met_through") == uid else e for e in sides
                )
                owner = row["uid"]
            if before == after:  # The change was only about them.
                db.execute("DELETE FROM history WHERE id = ?", (row["id"],))
            else:
                texts = (e and to_json(e) for e in (before, after))
                db.execute(
                    "UPDATE history SET uid = ?, before = ?, after = ? WHERE id = ?",
                    (owner, *texts, row["id"]),
                )
        remove_unused(db)

    def versions(self, uid: str) -> list[str]:
        """Every text a card had according to the history, the newest first."""
        with self.db() as db:
            rows = db.execute(
                "SELECT * FROM history WHERE kind = 'contact' AND uid = ? ORDER BY id DESC", (uid,)
            ).fetchall()
            return [text for z in with_photos(db, rows) for text in (z["after"], z["before"]) if text]

    # --- Versions from devices that contradict a change made elsewhere ---

    def add_conflict(self, uid: str, actor: str, card: str, base: str | None) -> None:
        """Once only: some devices send the same version again at every sync."""
        with self.db() as db:
            if not db.execute(
                "SELECT 1 FROM sync_conflict WHERE uid = ? AND actor = ? AND card = ?", (uid, actor, card)
            ).fetchone():
                db.execute(
                    "INSERT INTO sync_conflict (time, uid, actor, card, base) VALUES (?, ?, ?, ?, ?)",
                    (now(), uid, actor, card, base),
                )

    def conflicts(self, uid: str | None = None) -> list[dict]:
        with self.db() as db:
            where, values = ("WHERE uid = ?", (uid,)) if uid else ("", ())
            return [dict(z) for z in db.execute(f"SELECT * FROM sync_conflict {where} ORDER BY id", values)]

    def remove_conflict(self, number: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM sync_conflict WHERE id = ?", (number,))

    def history_entry(self, number: int) -> dict | None:
        with self.db() as db:
            rows = db.execute("SELECT * FROM history WHERE id = ?", (number,)).fetchall()
            return next(iter(with_photos(db, rows)), None)
