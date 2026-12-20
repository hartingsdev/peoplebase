"""Moments: what you did together, once for everyone who was there. And the button for writing to someone."""

import io
import json
import sqlite3
import zipfile
from datetime import date

import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_mcp import call_tools

from peoplebase.dav import Conflict
from peoplebase.service import NotFound
from peoplebase.store import Store
from peoplebase.vcard import InvalidInput
from peoplebase.web import message_link

ACTOR = "Test"


@pytest.fixture
def people(service):
    return {n: service.create({"first_name": n}, ACTOR) for n in ("Anna", "Ben", "Cem")}


def moments(service, uid):
    return service.contact(uid)["entries"]["moment"]


def add(service, uid, **details):
    service.set_entry(uid, "moment", {"title": "Barbecue", "date": "2026-07-04", **details}, ACTOR)


def test_a_moment_belongs_to_everyone_who_was_there(service, people):
    add(service, people["Anna"], people=[people["Ben"]], text="By the lake")
    (seen_by_anna,), (seen_by_ben,) = moments(service, people["Anna"]), moments(service, people["Ben"])
    assert seen_by_anna["id"] == seen_by_ben["id"] and seen_by_anna["version"] == seen_by_ben["version"]
    assert (seen_by_anna["people"], seen_by_anna["with"]) == ([people["Ben"]], ["Ben"])
    assert (seen_by_ben["people"], seen_by_ben["with"]) == ([people["Anna"]], ["Anna"])
    assert (seen_by_ben["title"], seen_by_ben["text"]) == ("Barbecue", "By the lake")
    assert moments(service, people["Cem"]) == []


def test_type_and_date_are_filled_in_and_nothing_else_is_required(service, people):
    service.set_entry(people["Anna"], "moment", {}, ACTOR)
    (m,) = moments(service, people["Anna"])
    assert (m["value"], m["date"], m["title"]) == ("meetup", date.today().isoformat(), "")
    assert service.history(people["Anna"])[0]["text"] == "Moment added: Met up"


def test_changing_it_from_the_page_of_any_participant(service, people):
    a, b, c = people.values()
    add(service, a, people=[b])
    (m,) = moments(service, b)
    new = {"title": "Picnic", "date": m["date"], "value": "other"}
    service.set_entry(b, "moment", {**new, "people": [a, c]}, ACTOR, m["id"], m["version"])
    assert [moments(service, x)[0]["title"] for x in (a, b, c)] == ["Picnic"] * 3
    with pytest.raises(Conflict):
        service.set_entry(a, "moment", {**new, "people": [b]}, ACTOR, m["id"], m["version"])
    # Whoever created it may be taken out like anyone else.
    service.set_entry(b, "moment", {**new, "people": [c]}, ACTOR, m["id"])
    assert moments(service, a) == [] and moments(service, c)[0]["with"] == ["Ben"]


def test_saving_it_unchanged_from_another_page_leaves_no_history(service, people):
    a, b, c = people.values()
    add(service, a, people=[c, b])
    before = len(service.history())
    for uid in (a, b, c):
        (m,) = moments(service, uid)
        details = {f: m[f] for f in ("title", "date", "value", "text", "people")}
        service.set_entry(uid, "moment", details, ACTOR, m["id"], m["version"])
    assert len(service.history()) == before


def test_removing_and_restoring_concerns_everyone(service, people):
    a, b, c = people.values()
    add(service, a, people=[b])
    number = moments(service, a)[0]["id"]
    with pytest.raises(NotFound):
        service.remove_entry(c, number, ACTOR)
    service.remove_entry(b, number, ACTOR)
    assert moments(service, a) == moments(service, b) == []
    for uid in (a, b):
        assert service.history(uid)[0]["text"] == "Moment removed: Barbecue"
    assert service.history(c)[0]["text"] == "Contact added"
    service.restore(service.history(b)[0]["id"], ACTOR)
    assert len(moments(service, a)) == len(moments(service, b)) == 1


def test_taking_someone_out_is_in_their_history_too(service, people):
    a, b, _ = people.values()
    add(service, a, people=[b])
    service.set_entry(a, "moment", {"title": "Barbecue"}, ACTOR, moments(service, a)[0]["id"])
    assert service.history(b)[0]["text"] == "Moment changed: Barbecue"


def test_taking_out_who_created_it_is_in_their_history_too(service, people):
    a, b, _ = people.values()
    add(service, a, people=[b])
    service.set_entry(b, "moment", {"title": "Picnic"}, ACTOR, moments(service, b)[0]["id"])
    assert service.history(a)[0]["text"] == "Moment changed: Picnic"


def test_deleted_participants_come_back_with_their_moments(service, people):
    a, b, c = people.values()
    add(service, a, people=[b, c])
    service.delete(a, ACTOR)
    (m,) = moments(service, b)
    assert m["with"] == ["Cem"]
    # Changing it in between must not forget the person who is hidden at the moment.
    service.set_entry(b, "moment", {"title": "Picnic", "people": [c]}, ACTOR, m["id"], m["version"])
    deleted = next(e for e in service.history() if e["text"] == "Contact deleted")
    service.restore(deleted["id"], ACTOR)
    assert [m["title"] for m in moments(service, a)] == ["Picnic"]
    assert sorted(moments(service, b)[0]["with"]) == ["Anna", "Cem"]


@pytest.mark.parametrize(
    "details",
    [{"value": "Blip"}, {"people": ["missing"]}, {"date": "soon"}, {"done": True}, {"title": "a\nb"}],
)
def test_invalid_moments(service, people, details):
    with pytest.raises(InvalidInput):
        add(service, people["Anna"], **details)
    assert moments(service, people["Anna"]) == []


def test_someone_twice_or_the_person_themselves_counts_once(service, people):
    a, b, _ = people.values()
    add(service, a, people=[b, a, b])
    assert moments(service, a)[0]["people"] == [b]


def test_other_entries_have_no_participants(service, people):
    with pytest.raises(InvalidInput):
        service.set_entry(people["Anna"], "pet", {"title": "Bello", "people": [people["Ben"]]}, ACTOR)


def test_search_finds_the_text_but_not_the_type(service, people):
    add(service, people["Anna"], people=[people["Ben"]])
    assert [k["name"] for k in service.contacts("barbecue")] == ["Anna", "Ben"]
    assert service.contacts("meetup") == []


def test_place_of_a_moment(service, people):
    add(service, people["Anna"], people=[people["Ben"]], place=" Lake Rursee ")
    add(service, people["Cem"], place="Town hall", date="2026-07-05")
    add(service, people["Cem"], place="Lake Rursee", date="2026-07-06")
    assert moments(service, people["Ben"])[0]["place"] == "Lake Rursee"
    assert [k["name"] for k in service.contacts("rursee")] == ["Anna", "Ben", "Cem"]
    assert service.place_suggestions() == ["Lake Rursee", "Town hall"]
    (m,) = moments(service, people["Ben"])
    service.set_entry(people["Ben"], "moment", {"title": "Barbecue"}, ACTOR, m["id"])
    service.restore(service.history(people["Ben"])[0]["id"], ACTOR)
    assert moments(service, people["Anna"])[0]["place"] == "Lake Rursee"
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        assert json.loads(z.read("contacts.json"))["contacts"][0]["entries"]["moment"][0]["place"]
    with pytest.raises(InvalidInput):
        service.set_entry(people["Anna"], "pet", {"title": "Bello", "place": "x"}, ACTOR)


def test_place_over_mcp(server, store, people):
    details = {"title": "Swimming", "place": "Lake Rursee"}
    (k,) = call_tools(
        server,
        store.create_key("Assistant", "api"),
        ("set_entry", {"uid": people["Anna"], "kind": "moment", "details": details}),
    )
    assert k["entries"]["moment"][0]["place"] == "Lake Rursee"


def test_place_on_the_pages(me, service, people):
    me.post("/moments", data={"kind": "moment", "place": "Lake Rursee", "people": [people["Anna"]]})
    me.post(f"/contacts/{people['Anna']}/entries", data={"kind": "moment", "title": "Tea", "place": "Café"})
    page, home = me.get(f"/contacts/{people['Anna']}").text, me.get("/").text
    assert "today, Lake Rursee" in page and "Met up, today, Café" in page and "Lake Rursee" in home
    for text, suggestions in ((page, "places"), (home, "home-places")):
        assert f'<datalist id="{suggestions}"><option value="Café">' in text
        assert f'list="{suggestions}"' in text


def test_export_contains_moments(service, people):
    add(service, people["Anna"], people=[people["Ben"]])
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        anna, ben, _ = json.loads(z.read("contacts.json"))["contacts"]
    assert anna["entries"]["moment"][0]["people"] == [people["Ben"]]
    assert ben["entries"]["moment"][0]["people"] == [people["Anna"]]


def test_a_database_from_before_still_works(service, store, people):
    service.set_entry(people["Anna"], "pet", {"title": "Bello"}, ACTOR)
    with sqlite3.connect(store.file) as db:
        db.execute("ALTER TABLE entry DROP COLUMN people")
        db.execute("ALTER TABLE entry DROP COLUMN place")
        db.execute("PRAGMA user_version = 0")
        db.execute(
            "UPDATE history SET after = json_remove(after, '$.people', '$.place') WHERE kind = 'entry'"
        )
    Store(store.file.parent)
    (pet,) = service.contact(people["Anna"])["entries"]["pet"]
    service.remove_entry(people["Anna"], pet["id"], ACTOR)
    with sqlite3.connect(store.file) as db:
        db.execute(
            "UPDATE history SET before = json_remove(before, '$.people', '$.place') WHERE kind = 'entry'"
        )
    service.restore(service.history(people["Anna"])[0]["id"], ACTOR)
    assert service.contact(people["Anna"])["entries"]["pet"][0]["title"] == "Bello"


# --- In the browser ---


def test_logging_a_moment_with_two_others(browser, service, people):  # noqa: F811
    for number in range(12):
        service.create({"first_name": f"Extra{number:02}"}, ACTOR)
    browser.goto(f"/contacts/{people['Anna']}")
    browser.get_by_text("Add a moment").click()
    form = browser.locator(".moments > details form")
    form.get_by_label("Title").fill("Barbecue")
    form.locator(".choices label", has_text="Called").click()
    for name in ("Ben", "Cem"):
        form.get_by_role("searchbox").fill(name)
        expect(form.locator(".people-picker label:visible", has_text="Extra")).to_have_count(0)
        form.locator(".people-picker label", has_text=name).click()
    form.get_by_role("button", name="Add").click()
    row = browser.locator(".moments .entry-row")
    expect(row).to_contain_text("Barbecue")
    expect(row).to_contain_text("Called, today")
    assert row.locator("a[data-person]").all_text_contents() == ["Ben", "Cem"]
    assert moments(service, people["Cem"])[0]["value"] == "call"


def test_editing_shows_who_was_there_first(browser, service, people):  # noqa: F811
    add(service, people["Anna"], people=[people["Cem"]])
    browser.goto(f"/contacts/{people['Anna']}")
    row = browser.locator(".moments .entry-row")
    row.hover()
    row.locator("summary").click()
    choices = row.locator(".people-picker input[type=checkbox]")
    assert choices.evaluate_all("es => es.map(e => e.checked)") == [True, False]
    expect(row).to_contain_text("Removes it for Cem too.")
    row.get_by_role("button", name="Save").click()
    expect(browser.locator(".moments .entry-row a[data-person]")).to_have_text("Cem")


def test_only_the_latest_moments_are_open(me, service, people):
    for day in range(1, 8):
        add(service, people["Anna"], title=f"Day {day}", date=f"2026-07-0{day}")
    page = me.get(f"/contacts/{people['Anna']}").text
    start, rest = page.split("Show 2 older")
    assert "Day 7" in start and "Day 3" in start and "Day 2" not in start and "Day 1" in rest


# --- Writing to someone ---


def contact(phones=(), methods=()):
    rows = [[{"value": v, "label": label} for label, v in pairs] for pairs in (phones, methods)]
    return {"phones": rows[0], "contact_methods": rows[1]}


@pytest.mark.parametrize(
    "phones, methods, link",
    [
        ([], [], None),
        ([("Home", "+49 241 1"), ("Mobile", "+49 (0) 171 23-45")], [], "sms:+491712345"),
        ([("", "0171 2345")], [], "sms:01712345"),
        ([("Work", "+49 241 1")], [], "sms:+492411"),
        ([("Fax", "+49 241 1")], [], None),
        ([("Mobile", "+49 171 1")], [("Signal", "+49 171 2345")], "https://signal.me/#p/+491712345"),
        ([("Mobile", "+49 171 1")], [("WhatsApp", "0049 171 2345")], "https://wa.me/491712345"),
        ([], [("Telegram", "@anna_m")], "https://t.me/anna_m"),
        ([], [("Telegram", "0049 171 2345")], "https://t.me/+491712345"),
        ([], [("Telegram", "+49 (0) 171 2345")], "https://t.me/+491712345"),
        ([("Mobile", "0171 1")], [("Telegram", "0171 2345")], "sms:01711"),
        ([], [("Telegram", "01712345")], None),
        ([], [("Threema", "abcd1234")], "https://threema.id/ABCD1234"),
        ([], [("Signal", "https://signal.me/#eu/x")], "https://signal.me/#eu/x"),
        # Without the country code nobody can tell the number. Then the text message is the better way.
        ([("Mobile", "0171 1")], [("Signal", "0171 1")], "sms:01711"),
        ([], [("Signal", "javascript:alert(1)")], None),
        ([], [("", "https://anna.example")], None),
    ],
)
def test_message_goes_to_the_messenger_first_then_as_a_text_message(phones, methods, link):
    assert message_link(contact(phones, methods)) == link


def test_message_button_on_the_page(me, service):
    fields = {"first_name": "Anna", "phones": [{"value": "+49 (0) 171 1", "label": "Mobile"}]}
    page = me.get(f"/contacts/{service.create(fields, ACTOR)}").text
    assert 'href="sms:+491711"' in page and 'href="tel:+491711"' in page
    without = me.get(f"/contacts/{service.create({'first_name': 'Ben'}, ACTOR)}").text
    assert "sms:" not in without
