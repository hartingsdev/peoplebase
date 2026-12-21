"""Short facts and interests about a person."""

import io
import json
import zipfile

import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_mcp import call_tools

from peoplebase.vcard import InvalidInput

ACTOR = "Test"


@pytest.fixture
def people(service):
    return {n: service.create({"first_name": n}, ACTOR) for n in ("Anna", "Ben", "Cem")}


def add(service, uid, kind, title, number=None):
    service.set_entry(uid, kind, {"title": title}, ACTOR, number)


def titles(service, uid, kind):
    return [e["title"] for e in service.contact(uid)["entries"][kind]]


def test_a_fact_is_one_line_and_stays_in_the_order_added(service, people):
    a = people["Anna"]
    add(service, a, "fact", "Allergic to cats")
    add(service, a, "fact", "Wants a record player")
    assert titles(service, a, "fact") == ["Allergic to cats", "Wants a record player"]
    assert service.history(a)[0]["text"] == "Fact added: Wants a record player"
    for wrong in ("", "two\nlines"):
        with pytest.raises(InvalidInput):
            add(service, a, "fact", wrong)


def test_an_interest_keeps_the_spelling_already_in_use(service, people):
    a, b, c = people.values()
    add(service, a, "interest", "Climbing")
    add(service, b, "interest", "climbing")
    add(service, c, "interest", "coffee")
    assert titles(service, b, "interest") == ["Climbing"]
    assert service.interests() == ["Climbing", "coffee"]
    number = service.contact(a)["entries"]["interest"][0]["id"]
    add(service, a, "interest", "CLIMBING", number)  # Ben spells it "Climbing"
    assert titles(service, a, "interest") == ["Climbing"]


def test_the_only_one_with_an_interest_can_respell_it(service, people):
    a = people["Anna"]
    add(service, a, "interest", "climbing")
    number = service.contact(a)["entries"]["interest"][0]["id"]
    add(service, a, "interest", "Climbing", number)
    assert titles(service, a, "interest") == ["Climbing"]


def test_nobody_has_an_interest_twice(service, people):
    a = people["Anna"]
    add(service, a, "interest", "Climbing")
    with pytest.raises(InvalidInput, match="Climbing"):
        add(service, a, "interest", "climbing")
    assert titles(service, a, "interest") == ["Climbing"]


def test_search_finds_both_and_an_interest_lists_who_shares_it(service, people):
    a, b, c = people.values()
    add(service, a, "interest", "Climbing")
    add(service, b, "interest", "Climbing")
    add(service, c, "fact", "Hates climbing")
    found = [k["first_name"] for k in service.contacts("climb")]
    assert found == ["Anna", "Ben", "Cem"]
    assert [k["first_name"] for k in service.contacts(interest="climbing")] == ["Anna", "Ben"]
    assert [k["first_name"] for k in service.contacts("ben", interest="Climbing")] == ["Ben"]


def test_removing_can_be_undone_and_both_are_exported(service, people):
    a = people["Anna"]
    add(service, a, "fact", "Allergic to cats")
    add(service, a, "interest", "Climbing")
    service.remove_entry(a, service.contact(a)["entries"]["fact"][0]["id"], ACTOR)
    assert titles(service, a, "fact") == []
    service.restore(service.history(a)[0]["id"], ACTOR)
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        (anna, *_) = json.loads(z.read("contacts.json"))["contacts"]
        assert "Climbing" not in z.read("contacts.vcf").decode()  # both stay in the app
    assert [e["title"] for kind in ("fact", "interest") for e in anna["entries"][kind]] == [
        "Allergic to cats",
        "Climbing",
    ]


def test_merging_keeps_each_only_once(service, people):
    a, b, _ = people.values()
    for uid in (a, b):
        add(service, uid, "interest", "Climbing")
        add(service, uid, "fact", "Vegetarian")
    add(service, b, "fact", "Has a dog")
    number = service.merge(a, b, {"first_name": "Anna"}, ACTOR)
    assert titles(service, a, "interest") == ["Climbing"]
    assert titles(service, a, "fact") == ["Vegetarian", "Has a dog"]
    service.restore(number, ACTOR)
    assert titles(service, b, "fact") == ["Vegetarian", "Has a dog"]
    assert titles(service, b, "interest") == titles(service, a, "interest") == ["Climbing"]


def test_on_the_pages(me, service, people):
    a, b, _ = people.values()
    add(service, a, "interest", "Ice & snow")
    add(service, b, "fact", "Has a dog")
    page = me.get(f"/contacts/{a}").text
    assert 'href="/people?interest=Ice+%26+snow"' in page
    listed = me.get("/people?interest=Ice+%26+snow").text
    assert "<strong>Anna<" in listed and "<strong>Ben<" not in listed
    assert 'name="interest" value="Ice &amp; snow"' in listed
    me.post(f"/contacts/{a}/entries", data={"kind": "fact", "title": "Sings"})
    assert titles(service, a, "fact") == ["Sings"]
    refused = me.post(f"/contacts/{a}/entries", data={"kind": "interest", "title": "ice & SNOW"})
    assert refused.status_code == 400


def test_added_and_removed_in_one_step(browser, service, people):  # noqa: F811
    a = people["Anna"]
    browser.goto(f"/contacts/{a}")
    field = browser.get_by_role("textbox", name="Add a fact")
    field.fill("Allergic to cats")
    field.press("Enter")
    expect(browser.locator("#person .facts li")).to_have_count(1)
    expect(field).to_be_focused()  # ready for the next one
    browser.get_by_role("button", name="Remove fact: Allergic to cats").click()
    expect(browser.locator("#person .facts li")).to_have_count(0)


def test_over_mcp(server, store, service, people):
    a = people["Anna"]
    key = store.create_key("AI", "api")
    _, one, found = call_tools(
        server,
        key,
        ("set_entry", {"uid": a, "kind": "interest", "details": {"title": "Coffee"}}),
        ("get_contact", {"uid": a}),
        ("search_contacts", {"interest": "coffee"}),
    )
    (interest,) = one["entries"]["interest"]
    assert interest["title"] == "Coffee" and [k["uid"] for k in found] == [a]
    call_tools(server, key, ("remove_entry", {"uid": a, "entry_id": interest["id"]}))
    assert titles(service, a, "interest") == []
