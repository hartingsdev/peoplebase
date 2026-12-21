"""Two contacts become one. Nothing is lost silently, and one click brings everything back."""

import json
import sqlite3

import pytest
from helpers import ADDRESS_BOOK, field, vcard
from PIL import Image
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_mcp import call_tools, key  # noqa: F401

from peoplebase import merging
from peoplebase import vcard as cards
from peoplebase.dav import Conflict, Dav
from peoplebase.service import ContactService
from peoplebase.store import NO_EXTRAS, Store
from peoplebase.vcard import FIELD_LABELS, FIELDS, InvalidInput

ACTOR = "Test"


def create(service, first="Anna", last="Muster", **more):
    return service.create({"first_name": first, "last_name": last, **more}, ACTOR)


@pytest.fixture
def two(service):
    return create(service), create(service)


def state(service, store):
    """Everything there is, without the history and what it numbers."""
    return {
        "contacts": service.contacts(),
        "cards": {uid: cards.parse(text).serialize() for uid, (_, _, text) in service.dav.cards().items()},
        "relationships": sorted(
            (b["a"], b["kind"], b["b"], b["since"], b["until"]) for b in store.relationships()
        ),
        "entries": store.entries(),
        "extras": {uid: e for uid, e in store.extras().items() if e != NO_EXTRAS},
        "me": store.me(),
        "distinct": store.distinct(),
        "incomplete": service.contacts_to_complete(),
    }


def photo(color):
    import io

    image = io.BytesIO()
    Image.new("RGB", (9, 9), color).save(image, "PNG")
    return image.getvalue()


# --- Values ---


def test_every_known_field_is_covered():
    """A new field has to be merged too. It only has to be in NO_EXTRAS or FIELDS, with a label."""
    covered = {*merging.SINGLE, *merging.LISTS, "photo"}
    assert {*NO_EXTRAS, *FIELDS} <= covered == FIELD_LABELS.keys()


@pytest.mark.parametrize("name", NO_EXTRAS)
def test_every_extra_moves(service, store, two, name):
    keep, other = two
    sample = {
        "gender": "f",
        "met_through": create(service, "Ben"),
        "on_devices": "never",
        "photos_link": "https://example.org/1",
    }
    value = sample.get(name, True if NO_EXTRAS[name] is False else "1980")
    if name == "archived":  # tests/test_archive.py, the one that stays decides
        return
    store.set_extras(other, {**NO_EXTRAS, name: value}, ACTOR)
    service.merge(keep, other, {}, ACTOR)
    assert store.extras()[keep][name] == value


VALUES = {"birthday": "1980-05-06", "circles": ["Choir"]} | {
    f: [{"value": "0241 5550199", "label": "Home"}] for f in ("phones", "emails")
}
VALUES |= {"contact_methods": [{"value": "@anna", "label": "Signal"}]}


@pytest.mark.parametrize("name", sorted(FIELDS - {"first_name", "last_name"}))
def test_every_value_of_the_card_moves(service, two, name):
    keep, other = two
    value = VALUES.get(name, "Something")
    if name == "addresses":
        value = [{"street": "Sample Road 1", "label": "Home"}]
    service.update(other, {name: value}, None, ACTOR)
    expected = service.contact(other)[name]
    service.merge(keep, other, {}, ACTOR)
    assert service.contact(keep)[name] == expected and len(service.contacts()) == 1


def test_differing_values_have_to_be_decided(service, two):
    keep, other = two
    service.update(keep, {"job": "Pilot", "birthday": "1980", "note": "Tea"}, None, ACTOR)
    service.update(other, {"job": "Carpenter", "birthday": "1981-05-06", "note": "Cake"}, None, ACTOR)
    plan = service.compare(keep, other)
    assert plan.differences == {
        "birthday": ("1980", "1981-05-06"),
        "job": ("Pilot", "Carpenter"),
        "note": ("Tea", "Cake"),
    }
    assert [plan.suggestion(f) for f in ("job", "birthday", "note")] == ["other", "other", "both"]
    with pytest.raises(merging.Undecided) as error:
        service.merge(keep, other, {"job": "Pilot"}, ACTOR)
    assert error.value.fields == ["birthday", "note"] and "Birthday" in str(error.value)
    with pytest.raises(InvalidInput):
        service.merge(keep, other, {"job": "a", "birthday": "", "note": "", "food": "Soup"}, ACTOR)
    assert len(service.contacts()) == 2
    service.merge(keep, other, {"job": "Pilot", "birthday": "1980-05-06", "note": "Tea\nCake"}, ACTOR)
    k = service.contact(keep)
    assert (k["job"], k["birthday"], k["note"]) == ("Pilot", "1980-05-06", "Tea\nCake")


@pytest.mark.parametrize(
    "ours, theirs, result",
    [
        ("1980", "1980-05-06", "1980-05-06"),
        ("1980-05-06", "--05-06", "1980-05-06"),
        ("~1980", "1980-05", "1980-05"),
        ("1980", "~1980", "1980"),
    ],
)
def test_birthdays_that_fit_are_no_question(service, two, ours, theirs, result):
    keep, other = two
    service.update(keep, {"birthday": ours}, None, ACTOR)
    service.update(other, {"birthday": theirs}, None, ACTOR)
    assert service.compare(keep, other).differences == {}
    service.merge(keep, other, {}, ACTOR)
    assert service.contact(keep)["birthday"] == result


@pytest.mark.parametrize(
    "ours, theirs, choice, value",
    [
        ("--05-06", "1980", "both", "1980-05-06"),
        ("1980-05", "--05-06", "both", "1980-05-06"),
        ("--05-06", "~1980", "keep", "--05-06"),
        ("~1980", "1985", "other", "1985"),
        ("1980-05", "1981", "keep", "1980-05"),
        ("1980-05", "1981-05-06", "other", "1981-05-06"),
    ],
)
def test_the_more_precise_birthday_is_suggested(service, store, two, ours, theirs, choice, value):
    keep, other = two
    service.update(keep, {"birthday": ours}, None, ACTOR)
    service.update(other, {"birthday": theirs}, None, ACTOR)
    plan = service.compare(keep, other)
    assert plan.suggestion("birthday") == choice and plan.value("birthday", choice) == value
    number = service.merge(keep, other, plan.suggested(), ACTOR)
    assert service.contact(keep)["birthday"] == value
    # On the card if there is a day, otherwise in the app, as after any other change.
    assert store.extras().get(keep, NO_EXTRAS)["born"] == (
        "" if len(value) == 10 or value.startswith("--") else value
    )
    service.restore(number, ACTOR)
    assert [service.contact(uid)["birthday"] for uid in two] == [ours, theirs]


def test_lists_are_united_and_keep_their_labels(service, two):
    keep, other = two
    mine = {
        "phones": [{"value": "0171 2345678"}, {"value": "0241 5550199", "label": "Home"}],
        "emails": [{"value": "a@example.org", "label": "Home"}],
        "addresses": [{"street": "Sample Road 1", "city": "Aachen", "label": "Home"}],
        "circles": ["Choir", "Work"],
        "contact_methods": [{"value": "https://example.org", "label": "Blog"}],
    }
    theirs = {
        "phones": [
            {"value": "+49 171 2345678", "label": "Mobile"},
            {"value": "0049 241 5550199", "label": "Office"},
            {"value": "030 1234567", "label": "Holiday flat"},
        ],
        "emails": [{"value": "A@example.org", "label": "Home"}, {"value": "b@example.org", "label": "Club"}],
        "addresses": [
            {"street": "sample road 1", "city": "Aachen", "label": "Home"},
            {"street": "Elsewhere 2", "label": "Cabin"},
        ],
        "circles": ["Family", "Choir"],
        "contact_methods": [
            {"value": "https://example.org/", "label": "Blog"},
            {"value": "@anna", "label": "Signal"},
        ],
    }
    service.update(keep, mine, None, ACTOR)
    service.update(other, theirs, None, ACTOR)
    assert service.compare(keep, other).notes == ["Phone, 0241 5550199: the label “Office” is dropped"]
    service.merge(keep, other, {}, ACTOR)
    k = service.contact(keep)
    assert k["phones"] == [
        {"value": "0171 2345678", "label": "Mobile"},
        {"value": "0241 5550199", "label": "Home"},
        {"value": "030 1234567", "label": "Holiday flat"},
    ]
    assert [(e["value"], e["label"]) for e in k["emails"]] == [
        ("a@example.org", "Home"),
        ("b@example.org", "Club"),
    ]
    assert [a["street"] for a in k["addresses"]] == ["Sample Road 1", "Elsewhere 2"]
    assert k["addresses"][1]["label"] == "Cabin"
    assert k["circles"] == ["Choir", "Work", "Family"]
    assert [e["label"] for e in k["contact_methods"]] == ["Blog", "Signal"]


def test_unknown_fields_of_both_are_kept_or_named(service, pc):
    one = ("X-FAVOURITE:1", "TZ:+01:00", "item1.X-ABDATE:2010-01-01", "item1.X-ABLABEL:First")
    two = (
        *(
            "X-FAVOURITE:1",
            "X-HOBBY:Chess",
            "TZ:+02:00",
            "item1.X-ABDATE:2015-01-01",
            "item1.X-ABLABEL:Second",
        ),
        *("TEL;TYPE=CELL,VOICE,PREF:0171 2345678", "ORG:Fnord;Sales"),
    )
    pc.put("a.vcf", vcard("a", "Anna", "Muster", *one), new=True)
    pc.put("b.vcf", vcard("b", "Anna", "Muster", *two).replace("FN:Anna Muster", "FN:Mum"), new=True)
    plan = service.compare("a", "b")
    assert sorted(plan.notes) == ["The detail TZ is dropped: +02:00", "The name “Mum” is dropped"]
    service.merge("a", "b", {}, ACTOR)
    text = pc.get(ADDRESS_BOOK + "a.vcf").text
    assert field(text, "X-HOBBY") == "Chess" and field(text, "TZ") == "+01:00"
    assert text.count("X-FAVOURITE") == 1 and "ORG:Fnord;Sales" in text and "VOICE" in text
    card = cards.parse(text)
    labels = {z.group: z.value for z in card.contents["x-ablabel"]}
    assert {z.value: labels[z.group] for z in card.contents["x-abdate"]} == {
        "2010-01-01": "First",
        "2015-01-01": "Second",
    }


def test_title_before_the_name_is_kept(service, pc):
    pc.put("a.vcf", vcard("a", "Anna", "Muster"), new=True)
    titled = vcard("b", "Anna", "Muster").replace("N:Muster;Anna;;;", "N:Muster;Anna;;Dr.;")
    pc.put("b.vcf", titled.replace("FN:Anna", "FN:Dr. Anna"), new=True)
    assert service.compare("a", "b").notes == []
    service.merge("a", "b", {}, ACTOR)
    assert service.contact("a")["name"] == "Dr. Anna Muster"


def test_photo(service, two):
    keep, other = two
    service.set_photo(other, photo("red"), ACTOR)
    number = service.merge(keep, other, {}, ACTOR)
    red = service.photo(keep)
    assert red
    service.restore(number, ACTOR)
    assert service.photo(keep) is None and service.photo(other) == red
    service.set_photo(keep, photo("blue"), ACTOR)
    blue = service.photo(keep)
    with pytest.raises(merging.Undecided):
        service.merge(keep, other, {}, ACTOR)
    service.restore(service.merge(keep, other, {"photo": keep}, ACTOR), ACTOR)
    assert service.photo(keep) == blue
    service.merge(keep, other, {"photo": other}, ACTOR)
    assert service.photo(keep) == red


# --- What belongs to the two ---


def test_everything_moves_and_comes_back(service, store, two):
    keep, other = two
    ben, cem, dora = (create(service, n, "Sample") for n in ("Ben", "Cem", "Dora"))
    service.set_relationship(keep, "friend", ben, ACTOR, "2015")
    service.set_relationship(other, "friend", ben, ACTOR, "2015-03", "2020")
    service.set_relationship(other, "parent", cem, ACTOR)
    service.set_relationship(dora, "manager", other, ACTOR, "2019")
    service.set_relationship(keep, "colleague", other, ACTOR)
    for uid, title, people in (
        (other, "Alone", []),
        (other, "Both", [keep, ben]),
        (cem, "Guest", [other, dora]),
        (ben, "Without", [cem]),
    ):
        service.set_entry(uid, "moment", {"title": title, "date": "2026-07-04", "people": people}, ACTOR)
    service.set_entry(other, "pet", {"title": "Bello"}, ACTOR)
    service.update(ben, {"met_through": other}, None, ACTOR)
    service.update(keep, {"met_through": other}, None, ACTOR)
    service.update(other, {"met_through": keep, "food": "Soup"}, None, ACTOR)
    service.set_me(other)
    service.set_distinct(other, dora, ACTOR)
    before = state(service, store)
    assert service.compare(keep, other).notes == [
        "The relationship between the two is dropped: Anna Muster and Anna Muster (colleagues)"
    ]
    number = service.merge(keep, other, {}, ACTOR)
    k = service.contact(keep)
    assert [(b["name"], b["kind"], b["since"], b["until"]) for b in k["relationships"]] == [
        ("Cem Sample", "child", "", ""),
        ("Dora Sample", "manager", "2019", ""),
        ("Ben Sample", "friend", "2015-03", "2020"),
    ]
    assert {m["title"]: m["with"] for m in k["entries"]["moment"]} == {
        "Alone": [],
        "Both": ["Ben Sample"],
        "Guest": ["Cem Sample", "Dora Sample"],
    }
    assert [e["title"] for e in k["entries"]["pet"]] == ["Bello"]
    assert k["me"] and k["food"] == "Soup" and k["met_through"] == ""
    assert service.contact(ben)["met_through"] == keep
    assert store.distinct() == {tuple(sorted((keep, dora)))}
    everywhere = json.dumps([store.relationships(), store.entries(), store.me()])
    assert other not in everywhere
    service.restore(number, ACTOR)
    assert state(service, store) == before


def test_a_period_that_doesnt_fit_is_named(service, two):
    keep, other = two
    ben = create(service, "Ben")
    service.set_relationship(keep, "friend", ben, ACTOR, "2015")
    service.set_relationship(other, "friend", ben, ACTOR, "2018")
    (note,) = service.compare(keep, other).notes
    assert "2015" in note and "2018" in note
    service.merge(keep, other, {}, ACTOR)
    assert [b["since"] for b in service.contact(keep)["relationships"]] == ["2015"]


def test_contradictions_are_said_before_and_change_nothing(service, store, two):
    keep, other = two
    ben = create(service, "Ben")
    service.set_relationship(keep, "parent", ben, ACTOR)
    service.set_relationship(other, "spouse", ben, ACTOR)
    before = state(service, store)
    assert "doesn’t fit" in service.compare(keep, other).problem
    with pytest.raises(InvalidInput, match="doesn’t fit"):
        service.merge(keep, other, {}, ACTOR)
    assert state(service, store) == before


def test_a_chosen_birthday_has_to_fit_the_children(service, two):
    keep, other = two
    child = create(service, "Ben", birthday="2000-01-01")
    service.set_relationship(keep, "parent", child, ACTOR)
    service.update(keep, {"birthday": "1970-01-01"}, None, ACTOR)
    service.update(other, {"birthday": "1999-01-01"}, None, ACTOR)
    with pytest.raises(InvalidInput, match="at least 12 years"):
        service.merge(keep, other, {"birthday": "1999-01-01"}, ACTOR)
    service.merge(keep, other, {"birthday": "1970-01-01"}, ACTOR)


def test_only_two_different_existing_contacts(service, two):
    keep, other = two
    for a, b in ((keep, keep), (keep, "unknown"), ("unknown", keep)):
        with pytest.raises((LookupError, InvalidInput)):
            service.merge(a, b, {}, ACTOR)
    version = service.contact(other)["version"]
    service.update(other, {"job": "Pilot"}, None, ACTOR)
    with pytest.raises(Conflict):
        service.merge(keep, other, {}, ACTOR, {other: version})


def test_who_stays(service, two):
    older, younger = two
    assert service.who_stays(younger, older) == (older, younger)
    service.set_relationship(younger, "friend", create(service, "Ben"), ACTOR)
    assert service.who_stays(older, younger) == (younger, older)
    service.set_me(older)
    assert service.who_stays(younger, older) == (older, younger)


def test_devices_see_one_change_and_one_deletion(service, two, pc, phone):
    keep, other = two
    service.update(keep, {"birthday": "--05-06"}, None, ACTOR)
    service.update(other, {"birthday": "1980-05-07", "job": "Pilot"}, None, ACTOR)
    names = {field(text, "UID"): name for name, text in phone.contacts().items()}
    token, *_ = phone.sync(ADDRESS_BOOK)
    number = service.merge(keep, other, {"birthday": "1980-05-06"}, ACTOR)
    token, changed, gone = phone.sync(ADDRESS_BOOK, token)
    assert (changed, gone) == ({names[keep]}, {names[other]}) and len(phone.events()) == 1
    assert phone.put(names[other].split("/")[-1], vcard(other), etag='"old"').status_code == 412
    service.restore(number, ACTOR)
    _, changed, gone = phone.sync(ADDRESS_BOOK, token)
    assert (changed, gone) == ({names[keep], names[other]}, set()) and len(phone.events()) == 2


# --- Undoing ---


def restarted(tmp_path):
    store = Store(tmp_path)
    return ContactService(Dav(tmp_path, store), store), store


def test_the_history_has_one_line_for_it(service, two):
    keep, other = two
    ben = create(service, "Ben")
    service.set_relationship(other, "friend", ben, ACTOR)
    service.update(other, {"food": "Soup", "job": "Pilot"}, None, ACTOR)
    number = service.merge(keep, other, {}, ACTOR)
    for uid in (None, keep, other, ben):
        first, second, *_ = service.history(uid)
        assert (first["id"], first["text"]) == (number, "Merged: Anna Muster and Anna Muster")
        assert first["uid"] == keep and "Merged" not in second["text"]
    again = service.restore(number, ACTOR)
    assert service.history()[0]["text"] == "Undone: Merged: Anna Muster and Anna Muster"
    service.restore(again, ACTOR)
    assert len(service.contacts()) == 2 and service.contact(keep)["job"] == "Pilot"


def test_undoing_after_a_restart(tmp_path, service, store, two):
    keep, other = two
    service.update(other, {"job": "Pilot", "food": "Soup"}, None, ACTOR)
    before = state(service, store)
    number = service.merge(keep, other, {}, ACTOR)
    service, store = restarted(tmp_path)
    service.restore(number, ACTOR)
    assert state(service, store) == before


def test_what_happened_since_is_said_and_kept(service, store, two):
    keep, other = two
    ben = create(service, "Ben")
    service.set_relationship(other, "friend", ben, ACTOR)
    number = service.merge(keep, other, {}, ACTOR)
    service.set_relationship(keep, "friend", ben, ACTOR, "2015")
    service.update(keep, {"job": "Pilot"}, None, ACTOR)
    after = state(service, store)
    with pytest.raises(InvalidInput, match="Anna Muster.*friends"):
        service.restore(number, ACTOR)
    assert state(service, store) == after


def test_something_new_is_no_obstacle(service, two):
    keep, other = two
    number = service.merge(keep, other, {}, ACTOR)
    service.set_entry(keep, "note", {"text": "New"}, ACTOR)
    service.restore(number, ACTOR)
    assert len(service.contact(keep)["entries"]["note"]) == 1 and len(service.contacts()) == 2


def test_older_changes_of_someone_merged_need_the_merge_undone_first(service, two):
    keep, other = two
    service.set_entry(other, "note", {"text": "Tea"}, ACTOR)
    number = service.contact(other)["entries"]["note"][0]["id"]
    service.set_entry(other, "note", {"text": "Cake"}, ACTOR, number)
    change = service.history(other)[0]["id"]
    merged = service.merge(keep, other, {}, ACTOR)
    with pytest.raises(InvalidInput, match="Undo that first"):
        service.restore(change, ACTOR)
    service.restore(merged, ACTOR)
    service.restore(change, ACTOR)
    assert service.contact(other)["entries"]["note"][0]["text"] == "Tea"
    service.delete(other, ACTOR)  # on its own, the merge is history
    service.restore(service.history(other)[1]["id"], ACTOR)


# --- Interruptions ---


@pytest.mark.parametrize("stop_at", ["save", "delete", "finish"])
@pytest.mark.parametrize("back", [False, True])
def test_an_interruption_is_completed_at_the_next_start(
    tmp_path, service, store, two, monkeypatch, stop_at, back
):
    """Like a power cut: whatever was still to be done is done when the app starts again."""
    keep, other = two
    ben = create(service, "Ben")
    service.set_relationship(other, "friend", ben, ACTOR)
    service.update(other, {"job": "Pilot"}, None, ACTOR)
    before = state(service, store)
    if back:
        number = service.merge(keep, other, {}, ACTOR)

    def cut(*_):
        raise KeyboardInterrupt

    target = service.store if stop_at == "finish" else service.dav
    if back and stop_at == "delete":
        stop_at = "save"
        real, calls = target.save, []

        def second(*args):  # the deleted one is back already, the other isn't as before yet
            calls.append(args)
            return cut() if len(calls) == 2 else real(*args)

        monkeypatch.setattr(target, stop_at, second)
    else:
        monkeypatch.setattr(target, stop_at, cut)
    with pytest.raises(KeyboardInterrupt):
        service.restore(number, ACTOR) if back else service.merge(keep, other, {}, ACTOR)
    service, store = restarted(tmp_path)
    if not back:
        k = service.contact(keep)
        assert k["job"] == "Pilot" and [b["uid"] for b in k["relationships"]] == [ben]
        assert len(service.contacts()) == 2
        service.restore(service.history()[0]["id"], ACTOR)
    assert state(service, store) == before


def test_an_interruption_in_the_database_changes_nothing(service, store, two, monkeypatch):
    keep, other = two
    service.set_relationship(other, "friend", create(service, "Ben"), ACTOR)
    service.update(other, {"food": "Soup"}, None, ACTOR)
    before, history = state(service, store), service.history()

    def broken(*_):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(Store, "_put_relationship", broken)
    with pytest.raises(sqlite3.OperationalError):
        service.merge(keep, other, {}, ACTOR)
    assert state(service, store) == before and service.history() == history


# --- Erasing ---


def test_erasing_the_merged_one_ends_undoing_but_takes_nothing_from_the_other(service, store, two):
    keep, other = two
    ben = create(service, "Ben")
    service.set_relationship(other, "friend", ben, ACTOR)
    service.set_distinct(other, ben, ACTOR)
    service.set_me(other)
    service.update(other, {"food": "Soup"}, None, ACTOR)
    service.merge(keep, other, {}, ACTOR)
    service.erase(other)
    with store.db() as db:
        everything = "".join(db.iterdump())
    assert other not in everything
    assert [b["uid"] for b in service.contact(keep)["relationships"]] == [ben]
    added, *rest = [e["text"] for e in service.history(keep)]
    assert added.startswith("Relationship added: ") and rest == ["Changed: Food", "Contact added"]


def test_erasing_someone_else_leaves_the_merge_undoable(service, store, two):
    keep, other = two
    ben = create(service, "Ben")
    service.set_relationship(other, "friend", ben, ACTOR)
    service.update(other, {"met_through": ben, "food": "Soup"}, None, ACTOR)
    service.set_entry(other, "moment", {"title": "Picnic", "people": [ben]}, ACTOR)
    service.set_distinct(other, ben, ACTOR)
    number = service.merge(keep, other, {}, ACTOR)
    service.delete(ben, ACTOR)
    service.erase(ben)
    service.restore(number, ACTOR)
    assert len(service.contact(other)["entries"]["moment"]) == 1 and service.contact(other)["food"] == "Soup"
    assert service.contact(keep)["entries"]["moment"] == [] and store.relationships() == []


# --- In the browser and over MCP ---


def test_merging_without_javascript(me, service, two):
    keep, other = two
    service.update(keep, {"job": "Pilot", "note": "Tea"}, None, ACTOR)
    service.update(other, {"job": "Carpenter", "note": "Cake", "food": "Soup"}, None, ACTOR)
    service.set_photo(keep, photo("red"), ACTOR)
    service.set_photo(other, photo("blue"), ACTOR)
    blue = service.photo(other)
    page = me.get(f"/contacts/{other}/merge/{keep}")
    assert (
        page.status_code == 200 and "Pilot" in page.text and "Carpenter" in page.text and "Soup" in page.text
    )
    versions = {f"version_{n}": service.contact(u)["version"] for n, u in (("keep", keep), ("other", other))}
    address = f"/contacts/{keep}/merge/{other}"
    old = me.post(
        address, data=versions | {"version_other": "1", "job": "keep", "note": "both", "photo": "other"}
    )
    assert old.status_code == 409 and "changed in the meantime" in old.text and len(service.contacts()) == 2
    missing = me.post(address, data=versions | {"job": "keep"})
    assert missing.status_code == 400 and "Note" in missing.text
    done = me.post(address, data=versions | {"job": "keep", "note": "both", "photo": "other"})
    assert done.url.path == f"/contacts/{keep}" and "are one contact now" in done.text
    k = service.contact(keep)
    assert (k["job"], k["note"], k["food"]) == ("Pilot", "Tea\nCake", "Soup") and service.photo(keep) == blue
    number = service.history()[0]["id"]
    assert f'action="/history/{number}/restore"' in done.text
    me.post(f"/history/{number}/restore")
    assert len(service.contacts()) == 2


def test_a_contradiction_on_the_page(me, service, two):
    keep, other = two
    ben = create(service, "Ben")
    service.set_relationship(keep, "parent", ben, ACTOR)
    service.set_relationship(other, "spouse", ben, ACTOR)
    page = me.get(f"/contacts/{keep}/merge/{other}").text
    assert "doesn’t fit" in page and "Merge into one contact" not in page


def test_comparing_merging_and_undoing_by_hand(browser, service, two):  # noqa: F811
    keep, other = two
    service.update(keep, {"job": "Pilot"}, None, ACTOR)
    service.update(other, {"job": "Carpenter"}, None, ACTOR)
    browser.goto(f"/contacts/{keep}")
    browser.get_by_role("link", name="Compare").click()
    browser.get_by_label("Pilot").check()
    browser.get_by_role("button", name="Merge into one contact").click()
    expect(browser.locator(".success")).to_contain_text("are one contact now")
    assert service.contact(keep)["job"] == "Pilot"
    browser.get_by_role("button", name="Undo").click()
    expect(browser.locator(".success")).to_contain_text("Change undone.")
    assert len(service.contacts()) == 2


def test_merging_over_mcp(server, key, service, two):  # noqa: F811
    keep, other = two
    service.update(keep, {"job": "Pilot"}, None, ACTOR)
    service.update(other, {"job": "Carpenter"}, None, ACTOR)
    call = {"keep_uid": keep, "other_uid": other}
    refused, done, history = call_tools(
        server,
        key,
        ("merge_contacts", call),
        ("merge_contacts", call | {"values": {"job": "Pilot and carpenter"}}),
        ("get_history", {"limit": 1}),
    )
    assert refused.startswith("ERROR") and all(w in refused for w in ("job", "Pilot", "Carpenter"))
    assert done["job"] == "Pilot and carpenter" and done["notes"] == []
    call_tools(server, key, ("restore", {"history_id": history[0]["id"]}))
    assert len(service.contacts()) == 2


def test_company_and_department_are_merged_one_by_one(service):
    """The company of the one and the department of the other, nothing disappears with the line."""
    a = service.create({"first_name": "Cem", "company": "Old", "department": "Research"}, "Test")
    b = service.create({"first_name": "Cem", "company": "New"}, "Test", someone_else=[a])
    service.merge(a, b, {"company": "New"}, "Test")
    k = service.contact(a)
    assert (k["company"], k["department"]) == ("New", "Research")
