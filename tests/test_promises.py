"""What you promised someone, until it is ticked off."""

import io
import json
import zipfile
from datetime import timedelta

import pytest
from helpers import app_today
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_mcp import call_tools

from peoplebase.service import NotFound

ACTOR = "Test"


@pytest.fixture
def people(service):
    return {n: service.create({"first_name": n}, ACTOR) for n in ("Anna", "Ben")}


def day(offset):
    return (app_today() + timedelta(days=offset)).isoformat()


def promise(service, uid, title, when="", **details):
    service.set_entry(uid, "promise", {"title": title, "date": when, **details}, ACTOR)


def of(service, uid):
    return service.contact(uid)["entries"]["promise"]


def listed(service):
    return [(p["title"], p["overdue"]) for p in service.promises()]


def test_overdue_first_then_by_date_then_without(service, people):
    a, b = people.values()
    this_year = str(app_today().year)
    promise(service, a, "Whenever")
    promise(service, b, "Some time this year", this_year)
    promise(service, a, "Next week", day(7))
    promise(service, b, "Yesterday", day(-1))
    promise(service, a, "Long ago", str(app_today().year - 1))
    promise(service, a, "Today", day(0))
    order = ["Long ago", "Yesterday", "Today", "Next week", "Some time this year", "Whenever"]
    if day(7)[:4] != this_year:  # the end of the year comes before next week then
        order[3:5] = order[4:2:-1]
    assert listed(service) == [(title, title in ("Long ago", "Yesterday")) for title in order]
    assert [p["name"] for p in service.promises()][:2] == ["Anna", "Ben"]
    assert [e["title"] for e in of(service, a)] == ["Long ago", "Today", "Next week", "Whenever"]


def test_ticking_off_can_be_undone(service, people):
    a = people["Anna"]
    promise(service, a, "Send the photos", day(3), text="All of them")
    promise(service, a, "Bring the drill", day(9))
    number = of(service, a)[0]["id"]
    service.set_done(a, number, True, ACTOR)
    assert [p["title"] for p in service.promises()] == ["Bring the drill"]
    done = of(service, a)[-1]  # what is done stays, at the end
    assert (done["title"], done["done"], done["text"], done["date"]) == (
        "Send the photos",
        True,
        "All of them",
        day(3),
    )
    service.restore(service.history(a)[0]["id"], ACTOR)
    assert [p["title"] for p in service.promises()] == ["Send the photos", "Bring the drill"]
    with pytest.raises(NotFound):
        service.set_done(people["Ben"], number, True, ACTOR)


def test_promises_to_deleted_contacts_are_hidden_and_come_back(service, people):
    a = people["Anna"]
    promise(service, a, "Send the photos")
    service.delete(a, ACTOR)
    assert service.promises() == []
    service.restore(service.history(a)[0]["id"], ACTOR)
    assert [p["name"] for p in service.promises()] == ["Anna"]


def test_merged_and_exported(service, people):
    a, b = people.values()
    promise(service, b, "Send the photos")
    service.merge(a, b, {"first_name": "Anna"}, ACTOR)
    assert [p["name"] for p in service.promises()] == ["Anna"]
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        (anna,) = json.loads(z.read("contacts.json"))["contacts"]
    assert anna["entries"]["promise"][0]["title"] == "Send the photos"


def test_ticking_off_on_the_pages(me, service, people):
    a = people["Anna"]
    assert "You promised" not in me.get("/").text
    for number in range(7):
        promise(service, a, f"Promise {number}", day(number - 1))
    home = me.get("/").text
    assert "You promised" in home and "Promise 4<" in home and "Promise 5<" not in home
    assert 'href="/promises"' in home
    assert home.count('class="overdue"') == 1
    everything = me.get("/promises").text
    assert "Promise 6<" in everything

    number = of(service, a)[0]["id"]
    ticked = me.post(f"/contacts/{a}/entries/{number}/done", data={"done": "yes", "back": "/"})
    assert ticked.url.path == "/" and "Promise 0<" not in ticked.text
    assert of(service, a)[-1]["done"]
    assert "Promise 0<" in me.get(f"/contacts/{a}").text
    me.post(f"/contacts/{a}/entries/{number}/done", data={"done": ""})
    assert not of(service, a)[0]["done"]
    elsewhere = me.post(f"/contacts/{a}/entries/{number}/done", data={"done": "yes", "back": "//example.org"})
    assert elsewhere.url.path == f"/contacts/{a}"
    assert me.post(f"/contacts/{a}/entries/999/done", data={"done": "yes"}).status_code == 404


def test_adding_and_ticking_off_in_the_browser(browser, service, people):  # noqa: F811
    a = people["Anna"]
    browser.goto(f"/contacts/{a}")
    field = browser.get_by_role("textbox", name="Add a promise")
    field.fill("Send the photos")
    field.press("Enter")
    browser.get_by_role("button", name="Done: Send the photos").click()
    expect(browser.locator("#person .done")).to_have_count(1)
    browser.get_by_role("button", name="Not done yet: Send the photos").click()
    expect(browser.locator("#person .done")).to_have_count(0)


def test_over_mcp(server, store, service, people):
    a = people["Anna"]
    key = store.create_key("AI", "api")
    _, open_ones = call_tools(
        server,
        key,
        ("set_entry", {"uid": a, "kind": "promise", "details": {"title": "Send the photos"}}),
        ("open_promises", {}),
    )
    ((found),) = open_ones
    assert (found["uid"], found["name"], found["title"]) == (a, "Anna", "Send the photos")
    entry = of(service, a)[0]
    details = {"title": "Send the photos", "done": True}
    call_tools(
        server, key, ("set_entry", {"uid": a, "kind": "promise", "details": details, "entry_id": entry["id"]})
    )
    assert service.promises() == []


def test_a_read_only_key_cannot_tick_off(server, store, service, people):
    a = people["Anna"]
    promise(service, a, "Send the photos")
    details = {"title": "Send the photos", "done": True}
    (refused,) = call_tools(
        server,
        store.create_key("AI", "api-read"),
        ("set_entry", {"uid": a, "kind": "promise", "details": details, "entry_id": of(service, a)[0]["id"]}),
    )
    assert refused.startswith("ERROR") and service.promises()
