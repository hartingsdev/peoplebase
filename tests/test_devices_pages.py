"""Devices, calendar and archive in the browser and for an AI."""

import json
from pathlib import Path

import pytest
from helpers import read_form, vcard
from test_mcp import call_tools

GERMAN = Path(__file__).parents[1] / "src/peoplebase/locales/de.json"


@pytest.fixture
def anna(pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1990-05-06", "CATEGORIES:Family"), new=True)


@pytest.fixture
def ben(pc):
    pc.put("b1.vcf", vcard("b1", "Ben", "Muster", "TEL:012"), new=True)


def test_the_form_has_both_switches(me, anna, pc):
    form = read_form(me.get("/contacts/a1/edit").text)
    assert form["on_devices"] == [""] and "no_birthday_event" not in form
    form |= {"on_devices": ["never"], "no_birthday_event": ["yes"]}
    page = me.post("/contacts/a1/edit", data=form).text
    assert "Not on your devices" in page and "Not in the birthday calendar" in page
    assert pc.contacts() == {} and pc.events() == {}
    again = read_form(me.get("/contacts/a1/edit").text)
    assert again["on_devices"] == ["never"] and again["no_birthday_event"] == ["yes"]


def test_the_list_can_be_filtered(me, anna, ben, service):
    service.update("a1", {"on_devices": "never", "no_birthday_event": True}, None, "Test")
    for view in ("off-devices", "no-calendar"):
        page = me.get(f"/people?view={view}").text
        assert "Anna Muster" in page and "Ben Muster" not in page
        assert f'href="/people?view={view}"' in me.get("/people").text


def test_archive_and_bring_back_on_the_page(me, anna, ben, pc):
    page = me.post("/contacts/a1/archive", data={"archived": "yes"}).text
    assert "Anna Muster has been archived." in page and len(pc.contacts()) == 1
    assert "Anna Muster" not in me.get("/people").text
    assert "Anna Muster" in me.get("/people?view=archive").text
    found = me.get("/people?search=muster").text
    assert found.index("Ben Muster") < found.index("Anna Muster") and "Archived" in found
    page = me.get("/contacts/a1").text
    assert "Bring back" in page
    me.post("/contacts/a1/archive", data={"archived": "no"})
    assert len(pc.contacts()) == 2 and "Anna Muster" in me.get("/people").text


def test_the_settings_show_how_many_would_go_before_saving(me, anna, ben, pc):
    page = me.get("/settings").text
    assert "2 of 2 contacts go to your devices." in page
    page = me.post("/settings/devices", data={"rule": "phone", "preview": "yes"}).text
    assert "With these rules, 1 of 2 contacts would go to your devices." in page
    assert 'value="phone" checked' in page and len(pc.contacts()) == 2
    page = me.post("/settings/devices", data={"rule": "phone"}).text
    assert "1 of 2 contacts go to your devices." in page and len(pc.contacts()) == 1
    assert "no rule fits" in me.get("/contacts/a1").text


@pytest.mark.parametrize(
    "rules, sentence",
    [
        ([], "Chosen: all contacts."),
        (["alive"], "Chosen: all living contacts."),
        (["phone"], "Chosen: contacts with a phone number."),
        (
            ["phone", "email", "circle:Family", "alive"],
            "Chosen: living contacts with a phone number, with an email address or in the circle “Family”.",
        ),
    ],
)
def test_the_settings_say_the_rules_in_words(me, anna, ben, rules, sentence):
    page = me.post("/settings/devices", data={"rule": rules, "preview": "yes"}).text
    assert sentence in page


def test_the_rules_in_german(me, anna):
    me.post("/language", data={"language": "de"})
    page = me.post("/settings/devices", data={"rule": ["circle:Family", "alive"], "preview": "yes"}).text
    german = json.loads(GERMAN.read_text())
    ways = german["in the circle \u201c{name}\u201d"].format(name="Family")
    assert german["Chosen: living contacts {ways}."].format(ways=ways) in page


def test_a_circle_can_be_ticked(me, anna, ben, pc):
    assert 'value="circle:Family"' in me.get("/settings").text
    page = me.post("/settings/devices", data={"rule": "circle:Family"}).text
    assert 'value="circle:Family" checked' in page and len(pc.contacts()) == 1


def test_an_ai_can_choose_circles(server, store, anna, ben, pc):
    key = store.create_key("Assistant", "api")
    results = call_tools(
        server,
        key,
        ("set_device_rules", {"rules": [], "circles": ["Family"]}),
        ("get_device_rules", {}),
    )
    assert results[0]["on_devices"] == 1
    assert results[1]["rules"] == [] and results[1]["circles"] == ["Family"]


def test_an_ai_that_says_nothing_about_circles_keeps_them(server, store, anna, ben, pc):
    key = store.create_key("Assistant", "api")
    results = call_tools(
        server,
        key,
        ("set_device_rules", {"rules": [], "circles": ["Family"]}),
        ("set_device_rules", {"rules": ["phone"]}),
        ("get_device_rules", {}),
        ("set_device_rules", {"rules": ["phone"], "circles": []}),
    )
    assert results[1]["on_devices"] == 2 and results[2]["circles"] == ["Family"]
    assert results[3]["on_devices"] == 1


def test_an_ai_can_do_the_same(server, store, anna, ben, pc):
    key = store.create_key("Assistant", "api")
    results = call_tools(
        server,
        key,
        ("set_device_rules", {"rules": ["phone"], "preview": True}),
        ("set_device_rules", {"rules": ["phone"]}),
        ("get_device_rules", {}),
        ("get_contact", {"uid": "a1"}),
        lambda r: (
            "update_contact",
            {"uid": "a1", "version": r[3]["version"], "fields": {"on_devices": "always"}},
        ),
        ("archive_contact", {"uid": "b1"}),
        ("search_contacts", {}),
        ("search_contacts", {"archived": True}),
        ("archive_contact", {"uid": "b1", "archived": False}),
    )
    assert results[0]["on_devices"] == 1 and results[1]["contacts"] == 2
    assert results[2]["rules"] == ["phone"] and results[3]["off_devices"] == "rules"
    assert results[4]["off_devices"] == "" and results[5]["archived"] is True
    assert [k["name"] for k in results[6]] == ["Anna Muster"]
    assert [k["name"] for k in results[7]] == ["Ben Muster"]
    assert len(pc.contacts()) == 2


def test_a_read_only_key_changes_nothing(server, store, anna, pc):
    key = store.create_key("Reader", "api-read")
    results = call_tools(
        server, key, ("set_device_rules", {"rules": ["phone"]}), ("archive_contact", {"uid": "a1"})
    )
    assert all(r.startswith("ERROR") for r in results) and len(pc.contacts()) == 1
