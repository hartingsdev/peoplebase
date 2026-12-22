"""Somebody who isn't in the address book yet, added together with the relationship."""

import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase.vcard import InvalidInput

ACTOR = "Test"


@pytest.fixture
def anna(service):
    return service.create({"first_name": "Anna", "last_name": "Muster"}, ACTOR)


def names(service):
    return sorted(k["name"] for k in service.everyone())


def test_the_contact_and_the_relationship_are_added_together(service, anna):
    uid = service.relate_new("Dora van Dyk", "child", anna, ACTOR, "2019")
    k = service.contact(uid)
    assert (k["first_name"], k["last_name"]) == ("Dora van", "Dyk")
    assert [(b["name"], b["since"]) for b in service.contact(anna)["relationships"]] == [
        ("Dora van Dyk", "2019")
    ]
    assert len(service.history(uid, 10)) == 2  # each can be undone on its own


@pytest.mark.parametrize(
    "name, kind, since, until, label",
    [
        ("Dora", "cousin-twice", None, None, None),
        ("Dora", "friend", "soon", None, None),
        ("Dora", "friend", "2020", "2019", None),
        ("Dora", "other", None, None, None),
        ("  ", "friend", None, None, None),
    ],
)
def test_nobody_is_added_if_something_is_refused(service, anna, name, kind, since, until, label):
    with pytest.raises(InvalidInput):
        service.relate_new(name, kind, anna, ACTOR, since, until, label)
    assert names(service) == ["Anna Muster"]


def add(me, first_name, **more):
    answer = me.post("/new", data={"first_name": first_name, **more}, follow_redirects=False)
    return answer.headers["location"]


def test_the_form_takes_a_new_name(me):
    anna = add(me, "Anna")
    page = me.post(f"{anna}/relationships", data={"person": "new:Ben", "kind": "friend"})
    assert page.status_code == 200
    assert "Ben" in me.get(anna).text and "Ben" in me.get("/people").text


def test_without_javascript_the_new_contact_comes_back_chosen(me):
    anna = add(me, "Anna")
    uid = anna.rsplit("/", 1)[1]
    assert f'href="/new?connect={uid}"' in me.get(anna).text
    assert f'name="connect" value="{uid}"' in me.get(f"/new?connect={uid}").text
    back = add(me, "Ben", connect=uid)
    assert back.startswith(f"{anna}?person=") and back.endswith("#relationships")
    ben = back.split("person=")[1].split("#")[0]
    assert f'<option value="{ben}" selected>' in me.get(back).text


def test_somebody_is_chosen_or_added_by_typing(browser, service):  # noqa: F811
    anna = service.create({"first_name": "Anna"}, ACTOR)
    service.create({"first_name": "Ben"}, ACTOR)
    browser.goto(f"/contacts/{anna}")
    browser.get_by_text("Add a relationship").click()
    field = browser.get_by_role("combobox", name="Person")
    field.fill("be")
    options = browser.get_by_role("listbox").get_by_role("option")
    expect(options).to_have_text(["Ben", "New: be"])
    field.fill("Dora")
    expect(options).to_have_text(["New: Dora"])
    field.press("ArrowDown")
    field.press("Enter")
    expect(field).to_have_value("Dora")
    browser.get_by_label("Type of relationship").select_option("friend")
    browser.locator("#relationships").get_by_role("button", name="Add", exact=True).click()
    expect(browser.locator("#relationships .surroundings")).to_contain_text("Dora")
    browser.get_by_text("Add a relationship").click()
    field = browser.get_by_role("combobox", name="Person")
    field.fill("Ben")
    options.first.click()
    browser.get_by_label("Type of relationship").select_option("friend")
    browser.locator("#relationships").get_by_role("button", name="Add", exact=True).click()
    expect(browser.locator("#relationships .surroundings").first).to_contain_text("Ben")
    assert names(service) == ["Anna", "Ben", "Dora"]
