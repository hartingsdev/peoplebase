"""Relationships with a period, and the ones that can't be true."""

import io
import json
import sqlite3
import zipfile
from datetime import date

import pytest
from helpers import app_today, read_form, vcard
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_mcp import call_tools

from peoplebase.store import Store
from peoplebase.vcard import InvalidInput

ACTOR = "Test"
TODAY = date(2026, 12, 20)


@pytest.fixture
def people(service):
    genders = {"Anna": "f", "Ben": "m", "Cleo": "f", "David": "m"}
    return {n: service.create({"first_name": n, "gender": g}, ACTOR) for n, g in genders.items()}


@pytest.fixture
def relate(service, people):
    """`relate("Ben", "child", "Anna")`, with a period if there is one."""

    def relate(person, kind, of, since=None, until=None):
        service.set_relationship(people[person], kind, people[of], ACTOR, since, until)

    return relate


def seen(service, uid):
    fields = ("name", "label", "since", "until", "ended")
    return [tuple(b[f] for f in fields) for b in service.contact(uid)["relationships"]]


# --- Period ---


def test_a_period_is_the_same_from_both_sides(service, people, relate):
    relate("Anna", "spouse", "David", "20.6.2015")
    relate("Ben", "colleague", "Anna", "2018", "Mar 2021")
    assert seen(service, people["David"]) == [("Anna", "Wife", "2015-06-20", "", False)]
    assert seen(service, people["Anna"]) == [
        ("David", "Husband", "2015-06-20", "", False),
        ("Ben", "Colleague", "2018", "2021-03", True),
    ]


def test_whoever_is_over_comes_after_the_current_ones(service, people, relate):
    relate("Ben", "spouse", "Anna", until="2012")
    relate("David", "friend", "Anna", until=app_today().isoformat())  # the last day still counts
    assert [(b[0], b[4]) for b in seen(service, people["Anna"])] == [("David", False), ("Ben", True)]


def test_the_period_changes_in_place_and_can_be_removed(service, people, relate):
    relate("Anna", "friend", "Ben")
    (b,) = service.contact(people["Anna"])["relationships"]
    service.set_period(b["id"], "2015", "", ACTOR)
    relate("Ben", "friend", "Anna")  # adding it again says nothing about the period
    (changed,) = service.contact(people["Ben"])["relationships"]
    assert (changed["id"], changed["since"]) == (b["id"], "2015")
    service.set_period(b["id"], "", "", ACTOR)
    assert seen(service, people["Anna"]) == [("Ben", "Friend", "", "", False)]


@pytest.mark.parametrize(
    "since, until", [("2015", "2014"), ("2015-06", "2015-05-31"), ("2015-06-20", "2015-06-19"), ("soon", "")]
)
def test_an_end_before_the_start_is_refused(service, people, relate, since, until):
    with pytest.raises(InvalidInput):
        relate("Anna", "friend", "Ben", since, until)
    assert seen(service, people["Anna"]) == []


@pytest.mark.parametrize("since, until", [("2015-06", "2015"), ("2015", "2015-03"), ("", "2015")])
def test_an_end_that_is_possible_is_accepted(service, people, relate, since, until):
    relate("Anna", "friend", "Ben", since, until)
    assert seen(service, people["Anna"])[0][2:4] == (since, until)


def test_history_describes_the_change_and_undoes_it(service, people, relate):
    relate("Ben", "child", "Anna", "2015")
    relate("Anna", "parent", "Ben", "2015", "2020-05")
    latest = service.history(people["Ben"])[0]
    assert latest["text"] == "Relationship changed: Anna is the parent of Ben, 2015 to May 2020"
    assert service.history(people["Ben"])[1]["text"].endswith("the parent of Ben, since 2015")
    service.restore(latest["id"], ACTOR)
    assert seen(service, people["Anna"])[0][2:4] == ("2015", "")
    service.remove_relationship(service.contact(people["Anna"])["relationships"][0]["id"], ACTOR)
    service.restore(service.history(people["Anna"])[0]["id"], ACTOR)
    assert seen(service, people["Anna"])[0][2:4] == ("2015", "")


def test_a_database_from_before_still_works(service, store, people, relate):
    relate("Anna", "friend", "Ben")
    with sqlite3.connect(store.file) as db:
        db.execute("ALTER TABLE relationship DROP COLUMN since")
        db.execute("ALTER TABLE relationship DROP COLUMN until")
        db.execute("PRAGMA user_version = 3")
    Store(store.file.parent)
    assert seen(service, people["Anna"]) == [("Ben", "Friend", "", "", False)]
    service.remove_relationship(service.contact(people["Anna"])["relationships"][0]["id"], ACTOR)
    with sqlite3.connect(store.file) as db:
        db.execute(
            "UPDATE history SET before = json_remove(before, '$.since', '$.until') WHERE after IS NULL"
        )
    service.restore(service.history(people["Anna"])[0]["id"], ACTOR)
    assert seen(service, people["Anna"]) == [("Ben", "Friend", "", "", False)]


def test_erasing_someone_leaves_no_trace_of_the_period(service, store, people, relate):
    relate("Anna", "friend", "Ben", "2015-06")
    relate("Anna", "friend", "Ben", None, "2017-04")
    relate("Anna", "friend", "Cleo", "2019")
    service.delete(people["Ben"], ACTOR)
    service.erase(people["Ben"])
    content = store.file.read_bytes()
    assert not any(trace in content for trace in (b"2015-06", b"2017-04", people["Ben"].encode()))
    assert seen(service, people["Anna"]) == [("Cleo", "Friend", "2019", "", False)]


def test_export_contains_the_period(service, people, relate):
    relate("Ben", "child", "Anna", "2015", "2016")
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        (b,) = json.loads(z.read("contacts.json"))["relationships"]
    expected = {"person": people["Anna"], "is": "parent", "of": people["Ben"]}
    assert b == {**expected, "since": "2015", "until": "2016"}


def test_period_over_mcp(server, store, people):
    ids = {"person": people["Anna"], "kind": "spouse", "of": people["David"]}
    added, kept, changed, wrong = call_tools(
        server,
        store.create_key("Assistant", "api"),
        ("set_relationship", {**ids, "since": "2015-06"}),
        ("set_relationship", ids),
        ("set_relationship", {**ids, "since": "", "until": "2020"}),
        ("set_relationship", {**ids, "since": "2021"}),
    )
    periods = [
        (e["relationships"][0]["since"], e["relationships"][0]["until"]) for e in (added, kept, changed)
    ]
    assert periods == [("2015-06", ""), ("2015-06", ""), ("", "2020")]
    assert wrong.startswith("ERROR")


# --- Anniversaries ---


def couples(service):
    coming = service.home(TODAY)["coming"]
    return [(c["kind"], {c["person"]["name"], c["with"]["name"]}, c["years"]) for c in coming if "with" in c]


def test_round_anniversaries_of_couples_once_each(service, people, relate):
    relate("Anna", "spouse", "David", "2016-12-24")
    relate("Anna", "partner", "David", "2006-12-28")
    relate("Ben", "partner", "Cleo", "2021-12-22")
    assert couples(service) == [("partner", {"Ben", "Cleo"}, 5), ("spouse", {"Anna", "David"}, 10)]
    service.set_me(people["Anna"])
    assert ("spouse", {"Anna", "David"}, 10) in couples(service)


@pytest.mark.parametrize(
    "since, until", [("2023-12-24", ""), ("2016-12", ""), ("2016-12-24", "2020"), ("2026-12-24", "")]
)
def test_no_anniversary(service, relate, since, until):
    relate("Anna", "spouse", "David", since, until)
    assert couples(service) == []


def test_no_anniversary_after_a_death(service, people, relate):
    relate("Anna", "spouse", "David", "2016-12-24")
    service.update(people["David"], {"deceased": True}, None, ACTOR)
    assert couples(service) == []


def test_anniversary_on_the_start_page(me, service, people, relate):
    today = app_today()
    start = f"{today.year - 10}-{today:%m-%d}" if (today.month, today.day) != (2, 29) else "2016-02-28"
    relate("Anna", "spouse", "David", start)
    assert "10 years married: Anna and David" in me.get("/").text
    service.set_me(people["David"])
    assert "10 years married: Anna and you" in me.get("/").text


# --- What can't be true ---


def refused(relate, *relationship):
    with pytest.raises(InvalidInput) as error:
        relate(*relationship)
    return str(error.value)


@pytest.mark.parametrize("kind", ["parent", "grandparent", "aunt_uncle", "step_parent", "godparent"])
def test_not_in_both_directions(service, people, relate, kind):
    relate("Anna", kind, "Ben")
    refused(relate, "Ben", kind, "Anna")
    assert len(seen(service, people["Anna"])) == 1


def test_the_message_says_what_is_in_the_way(relate):
    relate("Anna", "parent", "Ben")
    assert refused(relate, "Anna", "child", "Ben") == (
        "“Ben is the parent of Anna” doesn’t fit with “Anna is the parent of Ben”, which is already there."
    )
    assert "aunt" in refused(relate, "Ben", "aunt_uncle", "Anna")


def test_nobody_is_their_own_ancestor(service, people, relate):
    relate("Anna", "parent", "Ben")
    relate("Cleo", "child", "Ben")
    assert refused(relate, "Cleo", "parent", "Anna") == (
        "“Cleo is the parent of Anna” doesn’t fit, Anna would be among their own ancestors:"
        " Anna is the parent of Ben, Ben is the parent of Cleo."
    )
    refused(relate, "Cleo", "grandparent", "Anna")
    relate("Anna", "grandparent", "Cleo")
    service.delete(people["Ben"], ACTOR)
    refused(relate, "Cleo", "parent", "Anna")


@pytest.mark.parametrize(
    "first, second",
    [
        ("parent", "sibling"),
        ("grandparent", "sibling"),
        ("sibling", "spouse"),
        ("ex", "sibling"),
        ("child", "partner"),
        ("grandchild", "lover"),
        ("spouse", "ex"),
        ("ex", "partner"),
        ("sibling", "engaged"),
        ("engaged", "parent"),
        ("engaged", "ex"),
    ],
)
def test_kinds_that_exclude_each_other(relate, first, second):
    relate("Anna", first, "Ben")
    refused(relate, "Anna", second, "Ben")


@pytest.mark.parametrize(
    "kinds",
    [
        ("friend", "colleague"),
        ("colleague", "spouse"),
        ("ex", "friend"),
        ("cousin", "friend"),
        ("cousin", "spouse"),
        ("godparent", "aunt_uncle"),
        ("step_parent", "friend"),
        ("step_parent", "parent"),
        ("grandparent", "parent"),
        ("in_love_with", "loved_by"),
        ("manager", "report"),
        ("ex", "lover"),
        ("spouse", "partner"),
        ("engaged", "spouse"),
        ("partner", "engaged"),
        ("cousin", "engaged"),
    ],
)
def test_what_really_happens_is_accepted(service, people, relate, kinds):
    for kind in kinds:
        relate("Anna", kind, "Ben")
    assert len(seen(service, people["Anna"])) == 2


def test_married_first_and_separated_later(service, people, relate):
    relate("Anna", "spouse", "Ben", "2005")
    assert "until when" in refused(relate, "Anna", "ex", "Ben", "2015")
    relate("Anna", "spouse", "Ben", None, "2015")
    refused(relate, "Anna", "ex", "Ben", "2014")
    relate("Anna", "ex", "Ben", "2015-06")
    assert len(seen(service, people["Anna"])) == 2
    relate("Anna", "ex", "Cleo")
    relate("Anna", "spouse", "Cleo", "2001", "2003")  # it isn't known when the rest was


def test_engaged_is_mutual_and_has_words_for_both(service, people, relate):
    relate("Anna", "engaged", "Ben", "2024")
    assert seen(service, people["Anna"]) == [("Ben", "Fiancé", "2024", "", False)]
    assert seen(service, people["Ben"]) == [("Anna", "Fiancée", "2024", "", False)]


def test_engaged_first_and_separated_later(service, people, relate):
    relate("Anna", "engaged", "Ben", "2010", "2012")
    relate("Anna", "spouse", "Ben", "2012")
    relate("Anna", "ex", "Cleo", "2009")
    refused(relate, "Anna", "engaged", "Cleo")
    relate("Anna", "engaged", "Cleo", "2005", "2006")


def test_couples_are_the_current_spouses_fiances_and_partners(service, people, relate):
    relate("Anna", "spouse", "Ben")
    relate("Cleo", "engaged", "David")
    relate("Anna", "partner", "David", "2001", "2003")
    relate("Ben", "lover", "Cleo")
    relate("Ben", "sibling", "David")
    pair = lambda a, b: frozenset((people[a], people[b]))
    assert service.couples() == {pair("Anna", "Ben"), pair("Cleo", "David")}


def test_the_page_shows_a_couple_together(me, service, people, relate):
    for grandparent in ("Ben", "Cleo", "David"):
        relate(grandparent, "grandparent", "Anna")
    relate("Ben", "spouse", "David")
    page = me.get(f"/contacts/{people['Anna']}").text
    shown = page[page.index('class="surroundings"') :]
    assert shown.index(">Ben<") < shown.index(">David<") < shown.index(">Cleo<")


def test_two_spouses_are_possible(service, people, relate):
    relate("Anna", "spouse", "Ben")
    relate("Anna", "spouse", "David")
    assert len(seen(service, people["Anna"])) == 2


def test_parents_are_old_enough(service, people, relate):
    for name, birthday in (("Anna", "1990-05-06"), ("Ben", "2002-05-05"), ("Cleo", "2002-05-06")):
        service.update(people[name], {"birthday": birthday}, None, ACTOR)
    assert "6 May 1990" in refused(relate, "Anna", "parent", "Ben")
    refused(relate, "Anna", "child", "Cleo")
    relate("Anna", "step_parent", "Ben")
    relate("Anna", "godparent", "Ben")
    relate("Anna", "parent", "Cleo")
    service.update(people["David"], {"birthday": "--05-06"}, None, ACTOR)
    relate("Anna", "parent", "David")


def test_a_changed_birthday_has_to_fit_parents_and_children_too(
    me, server, store, service, people, relate, pc
):
    relate("Anna", "parent", "Ben")
    service.update(people["Anna"], {"birthday": "1990-05-06"}, None, ACTOR)
    error = "A parent is at least 12 years older."
    with pytest.raises(InvalidInput, match=error):
        service.update(people["Ben"], {"birthday": "2002-05-05"}, None, ACTOR)
    service.update(people["Ben"], {"birthday": "2002-05-06"}, None, ACTOR)
    uid = people["Anna"]
    form = read_form(me.get(f"/contacts/{uid}/edit").text)
    assert error in me.post(f"/contacts/{uid}/edit", data=form | {"day": "7"}).text
    call = {"uid": uid, "version": service.contact(uid)["version"], "fields": {"birthday": "1990-05-07"}}
    (refused,) = call_tools(server, store.create_key("Assistant", "api"), ("update_contact", call))
    assert refused.startswith("ERROR") and error in refused
    # Devices aren't refused. What is wrong already can still be changed.
    (name,) = [n for n, text in pc.contacts().items() if "FN:Anna" in text]
    name = name.split("/")[-1]
    card = vcard(uid, "Anna", "", "BDAY:1999-05-06")
    assert pc.put(name, card, pc.etag(name)).status_code < 300
    service.update(uid, {"birthday": "1998-05-06", "job": "Pilot"}, None, ACTOR)
    service.update(uid, {"birthday": ""}, None, ACTOR)


def test_contradictions_from_before_stay_editable_and_removable(me, service, store, people, relate):
    a, b = sorted((people["Anna"], people["Ben"]))
    store.set_relationship(a, "parent", b, ACTOR)
    store.set_relationship(b, "parent", a, ACTOR)
    store.set_relationship(a, "spouse", b, ACTOR)
    store.set_relationship(a, "ex", b, ACTOR)
    assert me.get(f"/contacts/{a}").status_code == me.get("/network").status_code == 200
    relate("Anna", "colleague", "Ben")
    items = service.contact(a)["relationships"]
    ex = next(i for i in items if i["kind"] == "ex")
    service.set_period(ex["id"], "2015", "", ACTOR)
    service.remove_relationship(ex["id"], ACTOR)
    service.restore(service.history(a)[0]["id"], ACTOR)  # going back is always possible
    assert len(service.contact(a)["relationships"]) == 5


def test_contradictions_over_mcp(server, store, people):
    ids = {"person": people["Anna"], "of": people["Ben"]}
    _, error = call_tools(
        server,
        store.create_key("Assistant", "api"),
        ("set_relationship", {**ids, "kind": "parent"}),
        ("set_relationship", {**ids, "kind": "child"}),
    )
    assert error.startswith("ERROR") and "which is already there" in error


# --- In the browser ---


def test_forms_without_javascript(me, service, people, relate):
    address = f"/contacts/{people['Anna']}/relationships"
    me.post(address, data={"person": people["Ben"], "kind": "friend", "since": "2015", "until": ""})
    (b,) = service.contact(people["Anna"])["relationships"]
    page = me.post(f"{address}/{b['id']}", data={"since": "2015", "until": "2021"})
    assert page.url.path == f"/contacts/{people['Anna']}" and "Friend, 2015 to 2021" in page.text
    response = me.post(
        address, data={"person": people["Ben"], "kind": "child", "since": "2020", "until": "2"}
    )
    assert response.status_code == 400 and "isn’t a date" in response.text
    assert me.post(f"{address}/999", data={"since": "2015"}).status_code == 404


def test_adding_refusing_and_changing_on_the_page(browser, service, people, relate):  # noqa: F811
    relate("Anna", "parent", "Ben")
    browser.goto(f"/contacts/{people['Anna']}")
    browser.evaluate("window.samePage = true")
    browser.get_by_text("Add a relationship").click()
    form = browser.locator(".add-relationship form")
    form.locator("[name=person]").select_option(people["Ben"])
    form.locator("[name=kind]").select_option("parent")
    form.get_by_label("Since").fill("2015")
    form.get_by_role("button", name="Add").click()
    expect(form.locator(".error")).to_contain_text("which is already there")
    assert form.locator("[name=since]").input_value() == "2015"
    form.locator("[name=kind]").select_option("colleague")
    form.get_by_role("button", name="Add").click()
    row = browser.locator(".surroundings li", has=browser.locator("small", has_text="Colleague"))
    expect(row).to_contain_text("Colleague, since 2015")
    row.hover()
    row.locator("summary").click()
    expect(row.locator("[name=kind]")).to_be_focused()
    row.get_by_label("Until").fill("Mar 2021")
    row.get_by_role("button", name="Save").click()
    expect(browser.locator(".surroundings .ended")).to_contain_text("Colleague, 2015 to March 2021")
    assert browser.evaluate("window.samePage")
    browser.allowed_errors = ("400",)


def test_the_network_shows_the_period(browser, service, people, relate):  # noqa: F811
    relate("Anna", "spouse", "David", "2005", "2015")
    relate("Anna", "ex", "David", "2015")
    relate("Anna", "colleague", "David", "2001")
    browser.goto(f"/network?person={people['Anna']}&with={people['David']}")
    card = browser.locator("#network-pair")
    expect(card.locator("li")).to_contain_text("Anna and David are separated, since 2015.")
    expect(card.locator("li")).to_contain_text("Anna and David work together, since 2001.")
    expect(card.locator("li small")).to_have_text("Earlier: married, 2005 to 2015.")
    card.locator("[name=kind]").select_option("friend")
    card.get_by_label("Since").fill("2020")
    card.get_by_role("button", name="Add").click()
    expect(browser.locator("#network-content")).to_contain_text("Friend, since 2020")
