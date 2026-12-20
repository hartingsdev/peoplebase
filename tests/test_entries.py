"""More details: food, date of death, how you met, contact methods and entries of all kinds."""

import io
import json
import sqlite3
import zipfile

import pytest
from helpers import ADDRESS_BOOK, field, read_form, vcard
from test_interface import browser  # noqa: F401

from peoplebase.dates import format_date, parse_date
from peoplebase.dav import Conflict
from peoplebase.service import NotFound
from peoplebase.store import Store
from peoplebase.vcard import InvalidInput

ACTOR = "Test"


@pytest.fixture
def anna(service):
    return service.create({"first_name": "Anna"}, ACTOR)


# --- Imprecise dates ---


@pytest.mark.parametrize(
    "entered, iso, text",
    [
        ("2014", "2014", "2014"),
        ("9.2014", "2014-09", "September 2014"),
        ("9/2014", "2014-09", "September 2014"),
        ("September 2014", "2014-09", "September 2014"),
        ("1.9.2014", "2014-09-01", "1 September 2014"),
        ("1. September 2014", "2014-09-01", "1 September 2014"),
        ("2014-09-01", "2014-09-01", "1 September 2014"),
        ("2014-09", "2014-09", "September 2014"),
        ("", "", ""),
    ],
)
def test_date_as_precise_as_known(entered, iso, text):
    assert parse_date(entered) == iso and format_date(iso) == text
    assert parse_date(text) == iso  # what is shown can also be entered again


@pytest.mark.parametrize("entered", ["sometime", "31.2.2014", "13.2014", "14", "0001", "1.9."])
def test_incomprehensible_date(entered):
    with pytest.raises(InvalidInput):
        parse_date(entered)


# --- Single details ---


def test_saving_new_details(service, anna):
    ben = service.create({"first_name": "Ben"}, ACTOR)
    new = {
        "food": "vegetarian\nno nuts",
        "met_on": "9.2014",
        "met_place": "Aachen",
        "met_through": ben,
        "death_date": "1.3.2024",
    }
    k = service.update(anna, new, None, ACTOR)
    assert (k["food"], k["met_on"], k["met_place"]) == (
        "vegetarian\nno nuts",
        "2014-09",
        "Aachen",
    )
    assert k["met_through"] == ben and k["met_through_name"] == "Ben"
    assert k["death_date"] == "2024-03-01" and k["deceased"] is True
    service.delete(ben, ACTOR)
    assert service.contact(anna)["met_through_name"] == ""


def test_met_through_must_be_another_existing_person(service, anna):
    for actor in (anna, "missing"):
        with pytest.raises(InvalidInput):
            service.update(anna, {"met_through": actor}, None, ACTOR)


def test_having_a_place_or_introducer_needs_no_completing(service, anna):
    assert len(service.contacts_to_complete()) == 1
    service.update(anna, {"met_place": "Aachen"}, None, ACTOR)
    assert service.contacts_to_complete() == []


def test_older_database_gets_all_new_columns(tmp_path):
    db = sqlite3.connect(tmp_path / "peoplebase.sqlite")
    db.execute("CREATE TABLE extras (uid TEXT PRIMARY KEY, how_met TEXT NOT NULL DEFAULT '')")
    db.execute("INSERT INTO extras VALUES ('a', 'Choir')")
    db.commit()
    db.close()
    details = Store(tmp_path).extras()["a"]
    assert details["how_met"] == "Choir" and details["food"] == "" and details["deceased"] is False


# --- Contact methods ---


def test_contact_methods_from_the_vcard_and_back(pc, service):
    lines = (
        "URL:https://anna.example",
        "item1.URL:https://t.me/anna",
        "item1.X-ABLabel:Telegram",
        "IMPP;X-SERVICE-TYPE=Signal:signal:+49 111",
        "IMPP:xmpp:anna@example.org",
    )
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", *lines), new=True)
    methods = service.contact("a1")["contact_methods"]
    assert methods == [
        {"value": "https://anna.example", "label": ""},
        {"value": "https://t.me/anna", "label": "Telegram"},
        {"value": "+49 111", "label": "Signal"},
        {"value": "anna@example.org", "label": "Xmpp"},
    ]
    service.update("a1", {"contact_methods": [*methods, {"value": "@anna", "label": "Threema"}]}, None, ACTOR)
    text = pc.get(ADDRESS_BOOK + "a1.vcf").text
    assert all(z in text.replace("X-ABLABEL", "X-ABLabel") for z in lines)
    assert service.contact("a1")["contact_methods"][-1] == {"value": "@anna", "label": "Threema"}
    service.update("a1", {"contact_methods": methods[1:2]}, None, ACTOR)
    text = pc.get(ADDRESS_BOOK + "a1.vcf").text
    assert field(text, "IMPP") is None and field(text, "URL") == "https://t.me/anna"


def test_contact_method_without_an_address_needs_a_name(service, anna):
    with pytest.raises(InvalidInput):
        service.update(anna, {"contact_methods": [{"value": "@anna", "label": ""}]}, None, ACTOR)
    k = service.update(anna, {"contact_methods": [{"value": "anna.example/blog", "label": ""}]}, None, ACTOR)
    assert k["contact_methods"] == [{"value": "https://anna.example/blog", "label": ""}]


# --- Entries ---


def entries_of(v, uid, kind):
    return v.contact(uid)["entries"][kind]


def test_entries_of_all_kinds(service, anna):
    service.set_entry(anna, "note", {"text": "Likes tea", "date": "19.12.2026"}, ACTOR)
    service.set_entry(anna, "event", {"title": "Move to Cologne", "date": "2020"}, ACTOR)
    service.set_entry(anna, "gift", {"title": "Book", "value": "20 €", "done": True}, ACTOR)
    service.set_entry(anna, "pet", {"title": "Bello", "value": "Dog"}, ACTOR)
    service.set_entry(anna, "link", {"title": "Immich", "value": "https://photos.example/p/1"}, ACTOR)
    (n,) = entries_of(service, anna, "note")
    assert (n["text"], n["date"]) == ("Likes tea", "2026-12-19")
    (g,) = entries_of(service, anna, "gift")
    assert (g["title"], g["value"], g["done"]) == ("Book", "20 €", True)
    assert entries_of(service, anna, "pet")[0]["value"] == "Dog"
    assert entries_of(service, anna, "link")[0]["title"] == "Immich"


def test_new_note_gets_the_current_date_and_the_newest_is_on_top(service, anna):
    service.set_entry(anna, "note", {"text": "old", "date": "2020"}, ACTOR)
    service.set_entry(anna, "note", {"text": "new"}, ACTOR)
    service.set_entry(anna, "note", {"text": "also new"}, ACTOR)
    items = entries_of(service, anna, "note")
    assert [n["text"] for n in items] == ["also new", "new", "old"]
    assert len(items[0]["date"]) == 10


def test_changing_an_entry_needs_the_matching_version(service, anna):
    service.set_entry(anna, "event", {"title": "Umzug"}, ACTOR)
    (e,) = entries_of(service, anna, "event")
    new = {"title": "Move to Cologne", "date": "2020"}
    service.set_entry(anna, "event", new, ACTOR, number=e["id"], version=e["version"])
    assert entries_of(service, anna, "event")[0]["title"] == "Move to Cologne"
    with pytest.raises(Conflict):
        service.set_entry(anna, "event", {"title": "x"}, ACTOR, number=e["id"], version=e["version"])


@pytest.mark.parametrize(
    "kind, details",
    [
        ("nonsense", {"title": "x"}),
        ("note", {"text": " "}),
        ("event", {"title": ""}),
        ("event", {"title": "a\nb"}),
        ("link", {"title": "Evil", "value": "javascript:alert(1)"}),
        ("link", {"title": "Empty", "value": ""}),
        ("pet", {"title": "Bello", "unknown": "x"}),
        ("gift", {"title": "Book", "date": "later"}),
    ],
)
def test_invalid_entries(service, anna, kind, details):
    with pytest.raises(InvalidInput):
        service.set_entry(anna, kind, details, ACTOR)
    assert not any(service.contact(anna)["entries"].values())


def test_entry_belongs_to_its_person(service, anna):
    ben = service.create({"first_name": "Ben"}, ACTOR)
    service.set_entry(anna, "pet", {"title": "Bello"}, ACTOR)
    number = entries_of(service, anna, "pet")[0]["id"]
    with pytest.raises(NotFound):
        service.set_entry(ben, "pet", {"title": "Rex"}, ACTOR, number=number)
    with pytest.raises(NotFound):
        service.remove_entry(ben, number, ACTOR)
    with pytest.raises(NotFound):
        service.set_entry("missing", "pet", {"title": "Rex"}, ACTOR)


def test_entries_can_be_undone(service, anna):
    def latest():
        return service.history(anna)[0]

    service.set_entry(anna, "pet", {"title": "Bello"}, ACTOR)
    e = entries_of(service, anna, "pet")[0]
    assert latest()["text"] == "Pet added: Bello"
    service.set_entry(anna, "pet", {"title": "Rex"}, ACTOR, number=e["id"])
    assert latest()["text"] == "Pet changed: Rex"
    service.restore(latest()["id"], ACTOR)
    assert entries_of(service, anna, "pet")[0]["title"] == "Bello"
    service.remove_entry(anna, e["id"], ACTOR)
    assert latest()["text"] == "Pet removed: Bello"
    service.restore(latest()["id"], ACTOR)
    assert entries_of(service, anna, "pet")[0]["title"] == "Bello"
    service.delete(anna, ACTOR)
    service.restore(latest()["id"], ACTOR)
    assert entries_of(service, anna, "pet")[0]["title"] == "Bello"


def test_unchanged_entry_leaves_no_history(service, anna):
    service.set_entry(anna, "pet", {"title": "Bello"}, ACTOR)
    e, before = entries_of(service, anna, "pet")[0], len(service.history())
    service.set_entry(anna, "pet", {"title": "Bello"}, ACTOR, number=e["id"], version=e["version"])
    assert len(service.history()) == before


def test_search_and_export_know_the_new_details(service, anna):
    service.update(anna, {"food": "vegetarian"}, None, ACTOR)
    service.set_entry(anna, "pet", {"title": "Bello"}, ACTOR)
    assert len(service.contacts("bello")) == len(service.contacts("vegetar")) == 1
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        (k,) = json.loads(z.read("contacts.json"))["contacts"]
    assert k["food"] == "vegetarian" and k["entries"]["pet"][0]["title"] == "Bello"


# --- In the browser ---


def test_entry_through_the_page(me, service, anna):
    path = f"/contacts/{anna}"
    response = me.post(path + "/entries", data={"kind": "gift", "title": "<b>Book</b>", "value": "20 €"})
    assert response.url.path == path and "&lt;b&gt;Book" in response.text and "<b>Book" not in response.text
    (e,) = entries_of(service, anna, "gift")
    details = {"kind": "gift", "title": "Book", "done": "yes", "number": e["id"], "version": e["version"]}
    me.post(path + "/entries", data=details)
    assert entries_of(service, anna, "gift")[0]["done"] is True
    me.post(path + f"/entries/{e['id']}/delete")
    assert entries_of(service, anna, "gift") == []


def test_error_as_a_fragment_is_plain_text(me, anna):
    headers = {"X-Fragment": "person"}
    response = me.post(f"/contacts/{anna}/entries", data={"kind": "event", "title": ""}, headers=headers)
    assert response.status_code == 400 and "<" not in response.text


def test_new_details_in_the_form(me, service, anna):
    ben = service.create({"first_name": "Ben"}, ACTOR)
    f = read_form(me.get(f"/contacts/{anna}/edit").text) | {
        "met_on": "September 2014",
        "met_place": "Aachen",
        "met_through": ben,
        "food": "vegan",
        "deceased": "yes",
        "death_date": "1.3.2024",
        "contact_method_value": ["@anna"],
        "contact_method_label": ["Signal"],
    }
    assert me.post(f"/contacts/{anna}/edit", data=f).status_code == 200
    k = service.contact(anna)
    assert (k["met_on"], k["met_through"], k["food"]) == ("2014-09", ben, "vegan")
    assert k["death_date"] == "2024-03-01" and k["contact_methods"] == [{"value": "@anna", "label": "Signal"}]
    before = len(service.history())
    me.post(f"/contacts/{anna}/edit", data=read_form(me.get(f"/contacts/{anna}/edit").text))
    assert len(service.history()) == before
    response = me.post(
        f"/contacts/{anna}/edit",
        data=f | {"version": service.contact(anna)["version"], "death_date": "soon"},
    )
    assert response.status_code == 400 and read_form(response.text)["death_date"] == ["soon"]


def test_conflict_shows_the_name_instead_of_the_uid(me, service, anna):
    ben = service.create({"first_name": "Ben"}, ACTOR)
    f = read_form(me.get(f"/contacts/{anna}/edit").text)
    service.update(anna, {"met_through": ben}, None, "Phone")
    response = me.post(f"/contacts/{anna}/edit", data=f)
    warning = response.text.split('role="alert"')[1].split("</dl>")[0]
    assert response.status_code == 409 and "Ben" in warning and ben not in warning


def test_fields_of_an_entry_are_wide_on_the_page_of_people(browser, service):  # noqa: F811
    """The page "People" has the class `people`, like the list of people in a moment."""
    service.create({"first_name": "Anna"}, "Test")
    browser.goto("/people?search=Anna")
    browser.locator(".list-item", has_text="Anna").click()
    browser.locator("#person").wait_for()
    for kind in ("Note", "Gift idea"):
        browser.locator(".add summary", has_text=kind).click()
        for box in browser.locator(".add details[open] input:not([type=checkbox], [type=hidden])").all():
            assert box.bounding_box()["width"] > 100
