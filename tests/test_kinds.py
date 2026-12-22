"""Everyday kinds of relationships, "other" in your own words, and people who need none."""

import io
import json
import sqlite3
import zipfile
from contextlib import closing

import pytest
from helpers import choose_person
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_mcp import call_tools

from peoplebase import schema
from peoplebase.store import Store
from peoplebase.vcard import InvalidInput

ACTOR = "Test"


@pytest.fixture
def people(service):
    names = ("Anna", "Ben", "Cleo")
    return {n: service.create({"first_name": n}, ACTOR) for n in names}


def seen(service, uid):
    return [(b["name"], b["label"], b["custom_label"]) for b in service.contact(uid)["relationships"]]


def add(service, people, person, kind, of, **details):
    service.set_relationship(people[person], kind, people[of], ACTOR, **details)


def alone(service):
    return [p["name"] for p in service.network()["alone"]]


# --- Kinds ---


def test_landlord_and_tenant_mirror_each_other(service, people):
    add(service, people, "Ben", "tenant", "Anna")
    assert seen(service, people["Ben"]) == [("Anna", "Landlord", "")]
    assert seen(service, people["Anna"]) == [("Ben", "Tenant", "")]


@pytest.mark.parametrize("kind, label", [("neighbour", "Neighbour"), ("acquaintance", "Acquaintance")])
def test_neighbours_and_acquaintances(service, people, kind, label):
    add(service, people, "Ben", kind, "Anna")
    assert seen(service, people["Anna"]) == [("Ben", label, "")]
    assert seen(service, people["Ben"]) == [("Anna", label, "")]
    assert alone(service) == ["Cleo"]


def test_other_is_called_what_you_write(service, people):
    add(service, people, "Ben", "other", "Anna", custom_label="  piano teacher ")
    assert seen(service, people["Anna"]) == [("Ben", "piano teacher", "piano teacher")]
    assert seen(service, people["Ben"]) == [("Anna", "piano teacher", "piano teacher")]
    latest = service.history(people["Anna"])[0]["text"]
    assert latest.startswith("Relationship added:") and "(piano teacher)" in latest


def test_the_label_of_other_can_be_changed_and_is_kept(service, people):
    add(service, people, "Ben", "other", "Anna", custom_label="doctor")
    add(service, people, "Ben", "other", "Anna", since="2020")
    assert seen(service, people["Anna"]) == [("Ben", "doctor", "doctor")]
    add(service, people, "Anna", "other", "Ben", custom_label="dentist")
    assert seen(service, people["Anna"]) == [("Ben", "dentist", "dentist")]
    change = service.history(people["Anna"], changes=True)[0]["changes"][0]["changes"]
    assert [(c["before"], c["after"]) for c in change] == [("doctor", "dentist")]
    service.restore(service.history(people["Anna"])[0]["id"], ACTOR)
    assert seen(service, people["Anna"]) == [("Ben", "doctor", "doctor")]


@pytest.mark.parametrize(
    "kind, custom_label, message",
    [
        ("other", None, "Say in a few words"),
        ("other", "  ", "Say in a few words"),
        ("other", "x" * 41, "at most 40"),
        ("neighbour", "doctor", "only goes with"),
    ],
)
def test_labels_that_are_refused(service, people, kind, custom_label, message):
    with pytest.raises(InvalidInput, match=message):
        add(service, people, "Ben", kind, "Anna", custom_label=custom_label)
    assert service.contact(people["Anna"])["relationships"] == []


def test_the_label_is_exported_and_survives_removing_and_undo(service, people):
    add(service, people, "Ben", "other", "Anna", custom_label="doctor")
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        (b,) = json.loads(z.read("contacts.json"))["relationships"]
    assert b["is"] == "other" and b["custom_label"] == "doctor"
    service.remove_relationship(service.contact(people["Anna"])["relationships"][0]["id"], ACTOR)
    service.restore(service.history(people["Anna"])[0]["id"], ACTOR)
    assert seen(service, people["Anna"]) == [("Ben", "doctor", "doctor")]


def test_merging_keeps_the_label_and_can_be_undone(service, people):
    add(service, people, "Ben", "other", "Cleo", custom_label="doctor")
    number = service.merge(people["Anna"], people["Ben"], {"first_name": "Anna"}, ACTOR)
    assert seen(service, people["Anna"]) == [("Cleo", "doctor", "doctor")]
    service.restore(number, ACTOR)
    assert seen(service, people["Ben"]) == [("Cleo", "doctor", "doctor")]


def test_merging_says_which_label_is_dropped(service, people):
    add(service, people, "Anna", "other", "Cleo", custom_label="doctor")
    add(service, people, "Ben", "other", "Cleo", custom_label="neighbour of my aunt")
    notes = service.compare(people["Anna"], people["Ben"]).notes
    assert any("neighbour of my aunt" in note for note in notes)


def test_new_kinds_over_mcp(server, store, people):
    ids = {"person": people["Ben"], "of": people["Anna"]}
    added, error = call_tools(
        server,
        store.create_key("Assistant", "api"),
        ("set_relationship", {**ids, "kind": "other", "custom_label": "plumber"}),
        ("set_relationship", {**ids, "kind": "other", "custom_label": ""}),
    )
    assert added["relationships"][0]["label"] == "plumber"
    assert error.startswith("ERROR") and "Say in a few words" in error


# --- Nobody has to be connected ---


def test_somebody_can_stay_alone_on_purpose(service, people):
    service.update(people["Cleo"], {"no_relationship": True}, None, ACTOR)
    assert alone(service) == ["Anna", "Ben"]
    assert service.contact(people["Cleo"])["no_relationship"] is True
    assert service.history(people["Cleo"])[0]["text"] == "Changed: No relationship needed"
    service.restore(service.history(people["Cleo"])[0]["id"], ACTOR)
    assert alone(service) == ["Anna", "Ben", "Cleo"]


def test_alone_on_purpose_over_mcp(server, store, service, people):
    version = service.contact(people["Cleo"])["version"]
    (changed,) = call_tools(
        server,
        store.create_key("Assistant", "api"),
        ("update_contact", {"uid": people["Cleo"], "version": version, "fields": {"no_relationship": True}}),
    )
    assert changed["no_relationship"] is True and alone(service) == ["Anna", "Ben"]


def test_the_list_on_the_network_page(me, service, people):
    page = me.get("/network").text
    for uid in people.values():
        assert f'href="/contacts/{uid}?connect=1#relationships"' in page
    version = service.contact(people["Cleo"])["version"]
    address = f"/contacts/{people['Cleo']}/no-relationship"
    response = me.post(address, data={"version": version, "needed": "no", "back": "/network"})
    assert response.url.path == "/network" and alone(service) == ["Anna", "Ben"]
    assert f"/contacts/{people['Cleo']}?connect=1" not in response.text

    person = me.get(f"/contacts/{people['Cleo']}").text
    assert "No relationship needed" in person
    version = service.contact(people["Cleo"])["version"]
    me.post(address, data={"version": version, "needed": "yes"})
    assert alone(service) == ["Anna", "Ben", "Cleo"]


def test_the_connect_link_opens_the_form(me, people):
    address = f"/contacts/{people['Anna']}"
    assert '<details class="add-relationship" open>' in me.get(f"{address}?connect=1").text
    assert '<details class="add-relationship">' in me.get(address).text


def test_other_without_javascript(me, service, people):
    address = f"/contacts/{people['Anna']}/relationships"
    data = {"person": people["Ben"], "kind": "other", "custom_label": "doctor"}
    assert "doctor" in me.post(address, data=data).text
    # A label typed before choosing another kind doesn't matter.
    me.post(address, data={"person": people["Cleo"], "kind": "neighbour", "custom_label": "doctor"})
    assert seen(service, people["Anna"]) == [("Cleo", "Neighbour", ""), ("Ben", "doctor", "doctor")]
    refused = me.post(address, data={"person": people["Cleo"], "kind": "other"})
    assert refused.status_code == 400 and "Say in a few words" in refused.text


def test_connecting_from_the_network(browser, service, people):  # noqa: F811
    browser.goto("/network")
    alone_list = browser.locator("#network-alone")
    if alone_list.get_attribute("open") != "":
        alone_list.locator("summary").click()
    alone_list.get_by_role("link", name="Connect Cleo").click()
    form = browser.locator("#network-content .add-relationship form")
    expect(form).to_be_visible()
    expect(form.locator("[name=custom_label]")).to_be_hidden()
    choose_person(form, "Anna")
    form.locator("[name=kind]").select_option("other")
    form.locator("[name=custom_label]").fill("doctor")
    form.get_by_role("button", name="Add").click()
    expect(browser.locator("#network-content .surroundings")).to_contain_text("doctor")


# --- The database ---


def test_labels_and_alone_get_columns(tmp_path):
    """Step 9. A database of step 8 keeps its data and can use both afterwards."""
    file = tmp_path / "peoplebase.sqlite"
    with closing(sqlite3.connect(file, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        for step in schema.STEPS[:8]:
            step(db)
        db.execute("PRAGMA user_version = 8")
        db.execute("INSERT INTO extras (uid, how_met) VALUES ('a', 'Choir')")
        db.execute("INSERT INTO relationship (a, kind, b) VALUES ('a', 'friend', 'b')")
    store = Store(tmp_path)
    assert store.extras()["a"]["how_met"] == "Choir" and store.extras()["a"]["no_relationship"] is False
    (b,) = store.relationships()
    assert b["kind"] == "friend" and "custom_label" not in b
    store.set_relationship("a", "other", "b", ACTOR, custom_label="doctor")
    assert store.relationships()[1]["custom_label"] == "doctor"
