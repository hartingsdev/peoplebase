"""The tables of the database, and the steps that bring an older file up to date.

The file knows its version (`PRAGMA user_version`), which is the number of steps it has behind it.
To change the format, write a function and append it to STEPS. A step that has been used with real
data is never changed again.
"""

import logging
import sqlite3
from contextlib import closing
from pathlib import Path

from .photo_archive import SIDES, keep_only_current, store_photos

log = logging.getLogger(__name__)

BASELINE = """
CREATE TABLE IF NOT EXISTS access_key (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('dav', 'api', 'api-read')),
    hash TEXT NOT NULL UNIQUE,
    created TEXT NOT NULL,
    last_used TEXT,
    revoked TEXT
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
    done INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS entry_uid ON entry (uid);
CREATE TABLE IF NOT EXISTS relationship (
    id INTEGER PRIMARY KEY,
    a TEXT NOT NULL,
    kind TEXT NOT NULL,
    b TEXT NOT NULL,
    UNIQUE (a, kind, b),
    CHECK (a <> b)
)
"""


def add_columns(db: sqlite3.Connection, table: str, **columns: str) -> None:
    """Adds the columns that are missing, for example `met_on="TEXT NOT NULL DEFAULT ''"`."""
    existing = {z["name"] for z in db.execute(f"PRAGMA table_info({table})")}
    for name, definition in columns.items():
        if name not in existing:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def _baseline(db: sqlite3.Connection) -> None:
    """Everything up to 20 December 2026. Files from before that have no version."""
    for statement in BASELINE.split(";"):
        db.execute(statement)
    text, yes_or_no = "TEXT NOT NULL DEFAULT ''", "INTEGER NOT NULL DEFAULT 0"
    add_columns(
        db,
        "extras",
        how_met=text,
        met_on=text,
        met_place=text,
        met_through=text,
        food=text,
        gender=text,
        deceased=yes_or_no,
        death_date=text,
        skipped=yes_or_no,
    )
    add_columns(db, "access_key", expires="TEXT", valid_days="INTEGER")  # without `expires`: no end
    add_columns(db, "entry", people="TEXT NOT NULL DEFAULT '[]'")  # who else it belongs to, as JSON


def _photos_once(db: sqlite3.Connection) -> None:
    """The history had a full copy of the photo in every version of a card."""
    db.execute("CREATE TABLE IF NOT EXISTS photo (hash TEXT PRIMARY KEY, data TEXT NOT NULL)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS history_photo (history INTEGER NOT NULL, side TEXT NOT NULL,"
        " position INTEGER NOT NULL, hash TEXT NOT NULL, PRIMARY KEY (history, side, position)) WITHOUT ROWID"
    )
    numbers = [z["id"] for z in db.execute("SELECT id FROM history WHERE kind = 'contact'")]
    for number in numbers:
        row = db.execute("SELECT before, after FROM history WHERE id = ?", (number,)).fetchone()
        texts = [store_photos(db, number, side, row[side]) for side in SIDES]
        db.execute("UPDATE history SET before = ?, after = ? WHERE id = ?", (*texts, number))


def _numbers_once(db: sqlite3.Connection) -> None:
    """Erasing removes entries from the history. "Undo" on an older page must not hit a new one then."""
    db.execute("ALTER TABLE history RENAME TO history_before")
    db.execute(
        "CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, actor TEXT NOT NULL,"
        " kind TEXT NOT NULL, uid TEXT NOT NULL, before TEXT, after TEXT)"
    )
    db.execute("INSERT INTO history SELECT id, time, actor, kind, uid, before, after FROM history_before")
    db.execute("DROP TABLE history_before")
    db.execute("CREATE INDEX history_uid ON history (uid)")


def _period_and_place(db: sqlite3.Connection) -> None:
    """Since when and until when a relationship lasts, and where a moment was. Dates as in `dates.py`."""
    text = "TEXT NOT NULL DEFAULT ''"
    add_columns(db, "relationship", since=text, until=text)
    add_columns(db, "entry", place=text)


def _partial_birthdays(db: sqlite3.Connection) -> None:
    """A year of birth, perhaps with the month or estimated. The card only gets whole birthdays."""
    add_columns(db, "extras", born="TEXT NOT NULL DEFAULT ''")


def _actions(db: sqlite3.Connection) -> None:
    """Several changes that belong together, and pairs who look like the same person but aren't."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS action (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,"
        " details TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)"
    )
    add_columns(db, "history", action="INTEGER")
    db.execute("CREATE INDEX IF NOT EXISTS history_action ON history (action)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS distinct_pair (a TEXT NOT NULL, b TEXT NOT NULL, PRIMARY KEY (a, b),"
        " CHECK (a < b)) WITHOUT ROWID"
    )


def _sync_conflicts(db: sqlite3.Connection) -> None:
    """A version of a card a device sent that contradicts a change made elsewhere. It waits for the owner.
    `base` is the version the device started from, if it is known."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS sync_conflict (id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL,"
        " uid TEXT NOT NULL, actor TEXT NOT NULL, card TEXT NOT NULL, base TEXT)"
    )
    db.execute("CREATE INDEX IF NOT EXISTS sync_conflict_uid ON sync_conflict (uid)")


def _every_year(db: sqlite3.Connection) -> None:
    """Events and dates of death that come round every year."""
    no = "INTEGER NOT NULL DEFAULT 0"
    add_columns(db, "entry", yearly=no)
    add_columns(db, "extras", death_yearly=no)


def _own_words_and_alone(db: sqlite3.Connection) -> None:
    """What an "other" relationship is, and who doesn't need any relationship."""
    add_columns(db, "relationship", custom_label="TEXT NOT NULL DEFAULT ''")
    add_columns(db, "extras", no_relationship="INTEGER NOT NULL DEFAULT 0")


def _presence(db: sqlite3.Connection) -> None:
    """Whether a contact goes to the devices and the birthday calendar, and whether it is archived."""
    yes_or_no = "INTEGER NOT NULL DEFAULT 0"
    add_columns(
        db, "extras", on_devices="TEXT NOT NULL DEFAULT ''", no_birthday_event=yes_or_no, archived=yes_or_no
    )


def _photo_links(db: sqlite3.Connection) -> None:
    """A link from a contact to their photos in a photo library."""
    add_columns(db, "extras", photos_link="TEXT NOT NULL DEFAULT ''")


def _no_old_photos(db: sqlite3.Connection) -> None:
    """The history keeps no photo that isn't in a contact any more."""
    keep_only_current(db)


STEPS = (
    _baseline,
    _photos_once,
    _numbers_once,
    _period_and_place,
    _partial_birthdays,
    _actions,
    _sync_conflicts,
    _every_year,
    _own_words_and_alone,
    _presence,
    _photo_links,
    _no_old_photos,
)


def upgrade(file: Path) -> None:
    """Creates the database or brings it up to date, each step completely or not at all."""
    with closing(sqlite3.connect(file, timeout=10, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        version = _version(db)
        if version > len(STEPS):
            raise SystemExit(
                f"{file} was written by a newer version of Peoplebase (format {version}, this one knows up to"
                f" {len(STEPS)}). Start the newer version again, or restore a backup from before the update."
            )
        if version < len(STEPS) and db.execute("SELECT 1 FROM sqlite_master").fetchone():
            _keep_copy(db, file, version)
        for number, step in enumerate(STEPS, 1):
            db.execute("BEGIN IMMEDIATE")
            if _version(db) < number:
                step(db)
                db.execute(f"PRAGMA user_version = {number}")
            db.execute("COMMIT")
        _shrink(db)


def copies(file: Path) -> list[Path]:
    """What `upgrade` kept from before, usually one file."""
    return list(file.parent.glob(f"{file.name}.v*"))


def _version(db: sqlite3.Connection) -> int:
    return db.execute("PRAGMA user_version").fetchone()[0]


def _keep_copy(db: sqlite3.Connection, file: Path, version: int) -> None:
    target = file.with_name(f"{file.name}.v{version}")
    unfinished = file.with_name(f"{target.name}.part")
    unfinished.unlink(missing_ok=True)
    unfinished.touch(0o600)
    with closing(sqlite3.connect(unfinished)) as copy:
        db.backup(copy)
    unfinished.chmod(file.stat().st_mode & 0o777)
    unfinished.replace(target)
    for old in copies(file):
        if old != target:
            old.unlink()


def _shrink(db: sqlite3.Connection) -> None:
    """A step may leave a lot of empty space. This also catches up if the last start was interrupted."""
    empty, pages = (db.execute(f"PRAGMA {name}").fetchone()[0] for name in ("freelist_count", "page_count"))
    if empty * 4 > pages:
        try:
            db.execute("VACUUM")
        except sqlite3.Error:  # for example a full disk, the data is complete all the same
            log.exception("The database could not be made smaller")
