"""Renaming, merging and removing a circle everywhere at once."""

import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_mcp import call_tools, key  # noqa: F401

from peoplebase.i18n import in_all_languages
from peoplebase.service import NotFound
from peoplebase.vcard import InvalidInput

ACTOR = "Test"


@pytest.fixture
def people(service):
    circles = {
        "Anna": ["Work", "Climbing", "Choir"],
        "Ben": ["Choir"],
        "Cem": ["Climbing", "Work"],
        "Dora": [],
    }
    return {n: service.create({"first_name": n, "circles": c}, ACTOR) for n, c in circles.items()}


def circles(service, people):
    return {name: service.contact(uid)["circles"] for name, uid in people.items()}


def test_renaming_keeps_the_order_and_everyone_else(service, people, pc):
    before, etags = circles(service, people), {n: pc.get(n).headers["ETag"] for n in pc.contacts()}
    number = service.rename_circle("Climbing", " Bouldering ", ACTOR)
    assert circles(service, people) == {
        "Anna": ["Work", "Bouldering", "Choir"],
        "Ben": ["Choir"],
        "Cem": ["Bouldering", "Work"],
        "Dora": [],
    }
    assert sum(pc.get(n).headers["ETag"] != etag for n, etag in etags.items()) == 2
    first, second, *_ = service.history()
    assert (first["name"], first["text"]) == ("Circles", "“Climbing” is now “Bouldering”")
    assert second["text"] == "Contact added"
    service.restore(number, ACTOR)
    assert circles(service, people) == before
    assert {n: pc.get(n).headers["ETag"] for n in etags} == etags


def test_merging_has_to_be_meant(service, people):
    before = circles(service, people)
    for name in ("Choir", "choir"):
        with pytest.raises(InvalidInput, match="“Choir” already exists"):
            service.rename_circle("Climbing", name, ACTOR)
    assert circles(service, people) == before
    number = service.rename_circle("Climbing", "choir", ACTOR, merge=True)
    assert circles(service, people)["Anna"] == ["Work", "Choir"]
    assert circles(service, people)["Cem"] == ["Choir", "Work"]
    service.restore(number, ACTOR)
    assert circles(service, people) == before


def test_only_the_spelling(service, people):
    service.rename_circle("Climbing", "climbing", ACTOR)
    assert circles(service, people)["Cem"] == ["climbing", "Work"]


def test_removing_keeps_the_contacts(service, people):
    service.remove_circle("Climbing", ACTOR)
    assert circles(service, people)["Cem"] == ["Work"] and len(service.contacts()) == 4
    assert service.history()[0]["text"] == "“Climbing” has been removed"


def test_what_is_refused(service, people):
    with pytest.raises(NotFound):
        service.rename_circle("Unknown", "a", ACTOR)
    for name in ("", "a\x01"):
        with pytest.raises(InvalidInput):
            service.rename_circle("Choir", name, ACTOR)
    number = service.history()[0]["id"]
    assert service.rename_circle("Choir", "Choir", ACTOR) is None and service.history()[0]["id"] == number


def test_undoing_says_who_was_changed_since(service, people):
    number = service.rename_circle("Climbing", "Bouldering", ACTOR)
    service.update(people["Cem"], {"job": "Pilot"}, None, ACTOR)
    with pytest.raises(InvalidInput, match="Cem"):
        service.restore(number, ACTOR)
    assert circles(service, people)["Anna"][1] == "Bouldering"


def test_common_names_in_several_languages(service):
    translated = in_all_languages("Family")[-1]
    uid = service.create({"first_name": "Anna", "circles": [translated]}, ACTOR)
    service.rename_circle(translated, "Family", ACTOR)
    assert service.contact(uid)["circles"] == ["Family"]
    assert [name for name, _ in service.circles()] == ["Family", "Friends", "Work"]


def test_in_the_settings_without_javascript(me, service, people):
    page = me.get("/settings").text
    assert "Climbing" in page and 'value="Friends"' not in page
    asked = me.post("/settings/circles", data={"circle": "Climbing", "name": "Choir"})
    assert asked.status_code == 409 and "already exists" in asked.text and 'name="merge"' in asked.text
    assert "Climbing" in circles(service, people)["Cem"]
    response = me.post("/settings/circles", data={"circle": "Climbing", "name": "Choir", "merge": "yes"})
    assert response.url.path == "/settings" and circles(service, people)["Cem"] == ["Choir", "Work"]
    number = service.history()[0]["id"]
    assert f'action="/history/{number}/restore"' in response.text
    me.post("/settings/circles", data={"circle": "Choir", "remove": "yes"})
    assert circles(service, people)["Ben"] == []


def test_renaming_by_hand(browser, service, people):  # noqa: F811
    browser.goto("/settings")
    browser.get_by_label("Rename: Climbing").click()
    browser.get_by_label("New name for “Climbing”").fill("Bouldering")
    browser.locator("details[open]").get_by_role("button", name="Rename").click()
    expect(browser.locator(".success")).to_contain_text("“Climbing” is now “Bouldering”.")
    assert circles(service, people)["Cem"] == ["Bouldering", "Work"]


def test_over_mcp(server, key, service, people):  # noqa: F811
    refused, done = call_tools(
        server,
        key,
        ("rename_circle", {"name": "Climbing", "new_name": "Choir"}),
        ("rename_circle", {"name": "Climbing", "new_name": "Choir", "merge": True}),
    )
    assert refused.startswith("ERROR") and "already exists" in refused
    assert not str(done).startswith("ERROR") and circles(service, people)["Cem"] == ["Choir", "Work"]
