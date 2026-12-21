"""The history keeps every photo once, and still gives back exactly the card from before."""

import base64
import random
import sqlite3
from contextlib import closing

import pytest
from helpers import vcard

from peoplebase import schema
from peoplebase.photo_archive import take_out
from peoplebase.store import Store

ACTOR = "Test"


def jpeg(seed=1, size=60_000):
    return b"\xff\xd8\xff\xe0" + random.Random(seed).randbytes(size)


def b64(image):
    return base64.b64encode(image).decode()


def folded(line, width=75, end="\r\n"):
    return (end + " ").join(line[i : i + width] for i in range(0, len(line), width))


def rows(store, query):
    with store.db() as db:
        return [tuple(z) for z in db.execute(query)]


IMAGE = b64(jpeg(size=3000))
FORMS = {
    "vCard 3": folded(f"PHOTO;ENCODING=b;TYPE=JPEG:{IMAGE}"),
    "other case, order and width": folded(f"photo;type=jpeg;encoding=B:{IMAGE}", 61),
    "not folded": f"PHOTO;ENCODING=b:{IMAGE}",
    "only line feeds": folded(f"PHOTO;ENCODING=b:{IMAGE}", end="\n"),
    "in a group": folded(f"item1.PHOTO;ENCODING=b;TYPE=JPEG:{IMAGE}"),
    "folded parameters": f"PHOTO;ENCODING=b;X-ABCROP-RECTANGLE=ABClipRect_1&0&0&9&\r\n 9&abc==;TYPE=JPEG:{folded(IMAGE)}",
    "vCard 2.1": f"PHOTO;JPEG;ENCODING=BASE64:\r\n {folded(IMAGE)}\r\n",
    "vCard 4": folded(f"PHOTO:data:image/jpeg;base64,{IMAGE}"),
    "vCard 4, escaped": folded(f"PHOTO:data:image/jpeg\\;base64\\,{IMAGE}"),
    "two photos": folded(f"PHOTO;ENCODING=b:{IMAGE}")
    + "\r\nNOTE:ü\U0001f600\r\n"
    + folded(f"PHOTO;ENCODING=b:{b64(jpeg(2, 900))}"),
}
NOT_A_PHOTO = {
    "a web address": "PHOTO;VALUE=uri:https://example.org/" + "a" * 300 + ".jpg",
    "a small one": "PHOTO;ENCODING=b;TYPE=PNG:iVBORw0KGgo=",
    "nothing": "PHOTO;ENCODING=b;TYPE=JPEG:",
    "a note about one": folded("NOTE:" + "x" * 70 + f"PHOTO;ENCODING=b:{IMAGE}"),
    "another field": f"X-PHOTO;ENCODING=b:{IMAGE}",
}


@pytest.mark.parametrize("lines", FORMS.values(), ids=FORMS)
def test_every_notation_comes_back_exactly(store, lines):
    card = vcard("a", "Anna", "Muster", lines, "NOTE:after")
    store.record(ACTOR, "contact", "a", None, card)
    store.record(ACTOR, "contact", "a", card, None)
    ((stored,),) = rows(store, "SELECT after FROM history WHERE id = 1")
    assert len(stored) < 500 and "NOTE:after" in stored
    deleted, added = store.history("a")
    assert added["after"] == deleted["before"] == card
    assert store.history_entry(1)["after"] == card and store.history_entry(1)["before"] is None


@pytest.mark.parametrize("line", NOT_A_PHOTO.values(), ids=NOT_A_PHOTO)
def test_everything_else_stays_in_the_text(store, line):
    card = vcard("a", "Anna", "Muster", line)
    store.record(ACTOR, "contact", "a", None, card)
    assert rows(store, "SELECT after FROM history") == [(card,)]
    assert rows(store, "SELECT count(*) FROM photo") == [(0,)]


def test_a_stored_text_is_never_taken_for_a_reference(store):
    """References are in a table of their own, so a card can look like a stored one."""
    stored, _ = take_out(vcard("a", "Anna", "Muster", FORMS["vCard 3"]))
    store.record(ACTOR, "contact", "a", stored, vcard("a", "Anna", "Muster", FORMS["vCard 3"]))
    (entry,) = store.history("a")
    assert entry["before"] == stored and IMAGE[:40] in entry["after"]


def test_changes_to_a_contact_store_its_photo_once(store, service, pc):
    pc.put(
        "a1.vcf", vcard("a1", "Anna", "Muster", folded(f"PHOTO;TYPE=jpeg;ENCODING=b:{b64(jpeg())}")), new=True
    )
    for n in range(20):
        service.update("a1", {"job": f"Job {n}"}, None, ACTOR)
    assert rows(store, "SELECT count(*) FROM photo") == [(1,)]
    assert store.file.stat().st_size < 250_000
    assert service.history("a1")[0]["text"] == "Changed: Job"
    assert store.created()["a1"]["by"] == "eM Client"


def test_undoing_gives_back_exactly_the_same_card_but_not_an_old_photo(store, service, pc):
    photo = folded(f"PHOTO;X-OWN=1;TYPE=jpeg;ENCODING=b:{b64(jpeg())}", 60)
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", photo, "X-OTHER:a;b"), new=True)
    service.set_photo("a1", None, ACTOR)
    assert service.history("a1")[0]["text"] == "Changed: Photo" and service.photo("a1") is None
    service.restore(service.history("a1")[0]["id"], ACTOR)
    assert service.photo("a1") is None  # the old one is not kept
    service.delete("a1", ACTOR)
    service.restore(service.history("a1")[0]["id"], ACTOR)
    assert service.contact("a1")["name"] == "Anna Muster" and service.photo("a1") is None
    (name,) = pc.contacts()
    pc.http.put(
        name,
        content=vcard("a1", "Anna", "Muster", photo, "X-OTHER:a;b").encode(),
        headers={"Content-Type": "text/vcard", "If-Match": pc.get(name).headers["ETag"]},
    )
    service.delete("a1", ACTOR)
    service.restore(service.history("a1")[0]["id"], ACTOR)
    assert service.photo("a1") == jpeg() and "X-OTHER:a;b" in next(iter(pc.contacts().values()))


# --- Converting a history from before ---


@pytest.fixture
def old(tmp_path, monkeypatch):
    """A database of version 1 with 30 changes to a contact with a photo, and what its history said."""
    with monkeypatch.context() as m:
        m.setattr(schema, "STEPS", schema.STEPS[:1])
        file = Store(tmp_path).file
    photo = folded(f"PHOTO;ENCODING=b;TYPE=JPEG:{b64(jpeg())}")
    cards = [vcard("a", "Anna", "Muster", f"TITLE:Job {n}", photo) for n in range(31)]
    with closing(sqlite3.connect(file)) as db, db:
        for n in range(30):
            values = (n + 5, "2026-12-19", ACTOR, "contact", "a", cards[n], cards[n + 1])
            db.execute("INSERT INTO history VALUES (?, ?, ?, ?, ?, ?, ?)", values)
        db.execute("INSERT INTO history VALUES (99, '2026-12-19', 'Test', 'extras', 'a', '{}', '{}')")
    return file, history(file)


def history(file):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT * FROM history ORDER BY id DESC").fetchall()


def converted(store):
    """The history without the columns that were added later."""
    columns = ("id", "time", "actor", "kind", "uid", "before", "after")
    return [tuple(e[c] for c in columns) for e in store.history("a", 100)]


def test_an_old_history_is_converted_and_the_file_gets_smaller(tmp_path, old):
    file, before = old
    size = file.stat().st_size
    store = Store(tmp_path)
    assert converted(store) == before
    assert file.stat().st_size < size / 10
    assert (tmp_path / "peoplebase.sqlite.v1").stat().st_size == size
    content = file.read_bytes()
    Store(tmp_path)
    assert file.read_bytes() == content


def test_interrupted_converting_loses_nothing(tmp_path, old, monkeypatch):
    file, before = old
    calls = []

    def interrupted(*arguments):
        calls.append(arguments)
        if len(calls) == 20:
            raise KeyboardInterrupt
        return store_photos(*arguments)

    store_photos = schema.store_photos
    with monkeypatch.context() as m:
        m.setattr(schema, "store_photos", interrupted)
        with pytest.raises(KeyboardInterrupt):
            Store(tmp_path)
    assert history(file) == before
    assert converted(Store(tmp_path)) == before


def test_the_file_shrinks_at_the_next_start_if_there_was_no_time_for_it(tmp_path, old, monkeypatch):
    file, before = old
    size = file.stat().st_size
    with monkeypatch.context() as m:
        m.setattr(schema, "_shrink", lambda db: None)
        Store(tmp_path)
    assert file.stat().st_size >= size
    assert converted(Store(tmp_path)) == before
    assert file.stat().st_size < size / 10
