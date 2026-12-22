"""The database knows its version. Older files are brought up to date, newer ones are left alone."""

import sqlite3
from contextlib import closing

import pytest

from peoplebase import schema
from peoplebase.store import Store

OLDEST = """
CREATE TABLE access_key (id INTEGER PRIMARY KEY, name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('dav', 'api', 'api-read')), hash TEXT NOT NULL UNIQUE,
    created TEXT NOT NULL, last_used TEXT, revoked TEXT);
CREATE TABLE history (id INTEGER PRIMARY KEY, time TEXT NOT NULL, actor TEXT NOT NULL,
    kind TEXT NOT NULL, uid TEXT NOT NULL, before TEXT, after TEXT);
CREATE TABLE extras (uid TEXT PRIMARY KEY, how_met TEXT NOT NULL DEFAULT '');
CREATE TABLE entry (id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT NOT NULL, kind TEXT NOT NULL,
    title TEXT NOT NULL, date TEXT NOT NULL, value TEXT NOT NULL, text TEXT NOT NULL, done INTEGER NOT NULL);
INSERT INTO extras VALUES ('a', 'Choir');
INSERT INTO entry VALUES (7, 'a', 'pet', 'Bello', '', '', '', 0);
INSERT INTO history VALUES (3, '2026-12-19T10:00:00+00:00', 'Phone', 'extras', 'a', '{}', '{"how_met": "Choir"}');
"""


@pytest.fixture
def file(tmp_path):
    """A database from before there were versions."""
    file = tmp_path / "peoplebase.sqlite"
    with closing(sqlite3.connect(file)) as db:
        db.executescript(OLDEST)
    return file


def version(file):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("PRAGMA user_version").fetchone()[0]


def columns(file):
    with closing(sqlite3.connect(file)) as db:
        tables = [name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {name: {z[1:5] for z in db.execute(f"PRAGMA table_info({name})")} for name in tables}


def copies(file):
    return sorted(f.name for f in file.parent.iterdir() if f.name.startswith(file.name + "."))


def test_a_new_database_has_the_latest_version_and_needs_no_copy(tmp_path):
    store = Store(tmp_path)
    assert version(store.file) == len(schema.STEPS) > 0
    assert copies(store.file) == []


def test_an_old_database_ends_up_like_a_new_one(tmp_path, file):
    store = Store(tmp_path)
    assert version(file) == len(schema.STEPS)
    assert columns(file) == columns(Store(tmp_path / "new").file)
    assert store.extras()["a"]["how_met"] == "Choir" and store.extras()["a"]["skipped"] is False
    assert store.extras()["a"]["born"] == ""
    assert [(e["id"], e["title"], e["people"]) for e in store.entries()] == [(7, "Bello", [])]
    assert [e["id"] for e in store.history()] == [3]


def test_one_copy_from_before_is_kept(tmp_path, file, monkeypatch):
    file.chmod(0o600)
    Store(tmp_path)
    Store(tmp_path)
    assert copies(file) == ["peoplebase.sqlite.v0"]
    copy = tmp_path / "peoplebase.sqlite.v0"
    assert version(copy) == 0 and "people" not in {name for name, *_ in columns(copy)["entry"]}
    assert copy.stat().st_mode & 0o777 == 0o600
    # The next change of the format replaces it.
    before = len(schema.STEPS)
    monkeypatch.setattr(schema, "STEPS", (*schema.STEPS, lambda db: db.execute("CREATE TABLE more (a)")))
    Store(tmp_path)
    assert copies(file) == [f"peoplebase.sqlite.v{before}"] and version(file) == before + 1


def test_a_failing_step_changes_nothing_and_is_repeated(tmp_path, file, monkeypatch):
    Store(tmp_path)
    steps, before = schema.STEPS, len(schema.STEPS)

    def failing(db):
        db.execute("CREATE TABLE more (a)")
        db.execute("UPDATE extras SET how_met = 'lost'")
        raise OSError("Power cut")

    monkeypatch.setattr(schema, "STEPS", (*steps, failing))
    with pytest.raises(OSError):
        Store(tmp_path)
    assert version(file) == before and "more" not in columns(file)
    monkeypatch.setattr(schema, "STEPS", (*steps, lambda db: db.execute("CREATE TABLE more (a)")))
    assert Store(tmp_path).extras()["a"]["how_met"] == "Choir"
    assert version(file) == before + 1 and "more" in columns(file)


def test_a_database_from_a_newer_app_is_not_touched(tmp_path):
    file = Store(tmp_path).file
    with closing(sqlite3.connect(file)) as db:
        db.execute("PRAGMA user_version = 99")
    content = file.read_bytes()
    with pytest.raises(SystemExit, match="newer version of Peoplebase.*99"):
        Store(tmp_path)
    assert file.read_bytes() == content and copies(file) == []


def test_conflicts_from_devices_get_a_table_of_their_own(tmp_path):
    """Added in step 7. A database of step 6 keeps its data and can keep conflicts afterwards."""
    file = tmp_path / "peoplebase.sqlite"
    with closing(sqlite3.connect(file, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        for step in schema.STEPS[:6]:
            step(db)
        db.execute("PRAGMA user_version = 6")
        db.execute("INSERT INTO extras (uid, how_met) VALUES ('a', 'Choir')")
    store = Store(tmp_path)
    assert version(file) == len(schema.STEPS) and store.extras()["a"]["how_met"] == "Choir"
    assert store.conflicts() == []
    store.add_conflict("a", "Phone", "BEGIN:VCARD\r\nEND:VCARD\r\n", None)
    assert [(c["uid"], c["actor"], c["base"]) for c in store.conflicts()] == [("a", "Phone", None)]


def test_devices_calendar_and_archive_are_remembered_per_contact(tmp_path):
    """Added in step 10. Whoever was there before is on the devices, in the calendar and not archived."""
    file = tmp_path / "peoplebase.sqlite"
    with closing(sqlite3.connect(file, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        for step in schema.STEPS[:9]:
            step(db)
        db.execute("PRAGMA user_version = 9")
        db.execute("INSERT INTO extras (uid, how_met) VALUES ('a', 'Choir')")
    store = Store(tmp_path)
    extra = store.extras()["a"]
    assert version(file) == len(schema.STEPS) and extra["how_met"] == "Choir"
    assert (extra["on_devices"], extra["no_birthday_event"], extra["archived"]) == ("", False, False)
    assert store.device_rules() == ()


def test_a_link_to_photos_gets_a_column_of_its_own(tmp_path):
    """Added in step 11. Nothing uses the column any more, the step stays as it was on main."""
    file = tmp_path / "peoplebase.sqlite"
    with closing(sqlite3.connect(file, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        for step in schema.STEPS[:10]:
            step(db)
        db.execute("PRAGMA user_version = 10")
        db.execute("INSERT INTO extras (uid, how_met) VALUES ('a', 'Choir')")
    assert Store(tmp_path).extras()["a"]["how_met"] == "Choir"
    with closing(sqlite3.connect(file)) as db:
        extras = dict(
            zip(
                ("how_met", "photos_link"),
                db.execute("SELECT how_met, photos_link FROM extras").fetchone(),
                strict=True,
            )
        )
    assert version(file) == len(schema.STEPS)
    assert (extras["how_met"], extras["photos_link"]) == ("Choir", "")
