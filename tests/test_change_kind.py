"""The kind of an existing relationship can be changed, as one change."""

import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_mcp import call_tools

from peoplebase.service import NotFound
from peoplebase.vcard import InvalidInput

ACTOR = "Test"


@pytest.fixture
def people(service):
    return {n: service.create({"first_name": n}, ACTOR) for n in ("Anna", "Ben", "Cleo")}


def relate(service, people, person, kind, of, **details):
    service.set_relationship(people[person], kind, people[of], ACTOR, **details)


def change(service, people, person, kind, of, number=None, **details):
    number = number or service.contact(people[of])["relationships"][0]["id"]
    service.set_relationship(people[person], kind, people[of], ACTOR, replaces=number, **details)


def seen(service, uid):
    return [(b["name"], b["kind"], b["since"], b["until"]) for b in service.contact(uid)["relationships"]]


def latest(service, uid):
    return service.history(uid)[0]


def test_both_sides_change_and_the_period_stays(service, people):
    relate(service, people, "Ben", "friend", "Anna", since="2010", until="2020")
    before = len(service.history())
    number = service.contact(people["Anna"])["relationships"][0]["id"]
    change(service, people, "Ben", "best_friend", "Anna")
    assert seen(service, people["Anna"]) == [("Ben", "best_friend", "2010", "2020")]
    assert seen(service, people["Ben"]) == [("Anna", "best_friend", "2010", "2020")]
    assert service.contact(people["Anna"])["relationships"][0]["id"] == number
    assert len(service.history()) == before + 1
    text = latest(service, people["Anna"])["text"]
    assert text.startswith("Relationship changed: ")
    old, new = text.split(" → ")
    assert "(friends), 2010 to 2020" in old and "(close friends), 2010 to 2020" in new


def test_until_can_be_set_in_the_same_step(service, people):
    relate(service, people, "Ben", "partner", "Anna", since="2010")
    change(service, people, "Ben", "ex", "Anna", until="2020")
    assert seen(service, people["Anna"]) == [("Ben", "ex", "2010", "2020")]


@pytest.mark.parametrize(
    "first, then, anna_sees, ben_sees",
    [("child", "parent", "parent", "child"), ("aunt_uncle", "cousin", "cousin", "cousin")],
)
def test_undo_and_history_from_both_sides(service, people, first, then, anna_sees, ben_sees):
    relate(service, people, "Ben", first, "Anna", since="2001")
    change(service, people, "Ben", then, "Anna")
    for name in ("Anna", "Ben"):
        assert latest(service, people[name])["text"].startswith("Relationship changed:"), name
    assert seen(service, people["Anna"]) == [("Ben", anna_sees, "2001", "")]
    assert seen(service, people["Ben"]) == [("Anna", ben_sees, "2001", "")]
    service.restore(latest(service, people["Anna"])["id"], ACTOR)
    assert seen(service, people["Anna"]) == [("Ben", first, "2001", "")]
    service.restore(latest(service, people["Ben"])["id"], ACTOR)  # and undoing the undo
    assert seen(service, people["Anna"]) == [("Ben", anna_sees, "2001", "")]


def test_undo_is_refused_after_a_later_change(service, people):
    relate(service, people, "Ben", "friend", "Anna")
    change(service, people, "Ben", "best_friend", "Anna")
    first = latest(service, people["Anna"])["id"]
    change(service, people, "Ben", "colleague", "Anna")
    with pytest.raises(InvalidInput, match="changed since"):
        service.restore(first, ACTOR)
    assert seen(service, people["Anna"]) == [("Ben", "colleague", "", "")]


def test_to_and_from_other(service, people):
    relate(service, people, "Ben", "acquaintance", "Anna")
    change(service, people, "Ben", "other", "Anna", custom_label="doctor")
    assert service.contact(people["Anna"])["relationships"][0]["label"] == "doctor"
    change(service, people, "Ben", "neighbour", "Anna")
    (b,) = service.contact(people["Anna"])["relationships"]
    assert (b["kind"], b["custom_label"]) == ("neighbour", "")
    service.restore(latest(service, people["Anna"])["id"], ACTOR)
    assert service.contact(people["Anna"])["relationships"][0]["label"] == "doctor"


def test_contradictions_are_refused_like_when_adding(service, people):
    relate(service, people, "Anna", "parent", "Ben")
    relate(service, people, "Ben", "parent", "Cleo")
    relate(service, people, "Anna", "friend", "Cleo")
    friendship = next(b for b in service.contact(people["Cleo"])["relationships"] if b["kind"] == "friend")
    with pytest.raises(InvalidInput, match="their own ancestors"):
        change(service, people, "Cleo", "parent", "Anna", number=friendship["id"])
    assert ("Anna", "friend", "", "") in seen(service, people["Cleo"])


def test_not_into_one_that_is_there_already(service, people):
    relate(service, people, "Ben", "friend", "Anna")
    number = service.contact(people["Anna"])["relationships"][0]["id"]
    relate(service, people, "Ben", "colleague", "Anna")
    with pytest.raises(InvalidInput, match="already there"):
        change(service, people, "Ben", "colleague", "Anna", number=number)
    assert len(service.contact(people["Anna"])["relationships"]) == 2


def test_only_the_relationship_of_these_two(service, people):
    relate(service, people, "Ben", "friend", "Anna")
    number = service.contact(people["Anna"])["relationships"][0]["id"]
    with pytest.raises(NotFound):
        change(service, people, "Cleo", "colleague", "Anna", number=number)
    assert seen(service, people["Anna"]) == [("Ben", "friend", "", "")]


def test_erasing_takes_the_changed_relationship_out_of_the_history(service, store, people):
    relate(service, people, "Ben", "child", "Anna")
    change(service, people, "Ben", "parent", "Anna")
    for uid in (people["Anna"], people["Ben"]):
        assert any(uid in f"{e['uid']}{e['before']}{e['after']}" for e in store.history())
    service.delete(people["Anna"], ACTOR)
    service.erase(people["Anna"])
    assert not any(people["Anna"] in f"{e['uid']}{e['before']}{e['after']}" for e in store.history())


def test_over_mcp(server, store, service, people):
    relate(service, people, "Ben", "friend", "Anna", since="2015")
    number = service.contact(people["Anna"])["relationships"][0]["id"]
    ids = {"person": people["Ben"], "of": people["Anna"], "relationship_id": number}
    changed, wrong = call_tools(
        server,
        store.create_key("Assistant", "api"),
        ("set_relationship", {**ids, "kind": "best_friend"}),
        ("set_relationship", {**ids, "kind": "colleague", "relationship_id": 999}),
    )
    (b,) = changed["relationships"]
    assert (b["kind"], b["name"], b["since"]) == ("best_friend", "Anna", "2015")
    assert seen(service, people["Anna"]) == [("Ben", "best_friend", "2015", "")]
    assert wrong.startswith("ERROR")


def test_without_javascript(me, service, people):
    relate(service, people, "Ben", "friend", "Anna", since="2015")
    number = service.contact(people["Anna"])["relationships"][0]["id"]
    address = f"/contacts/{people['Anna']}/relationships/{number}"
    data = {"who": people["Ben"], "kind": "other", "custom_label": "doctor", "since": "2015", "until": ""}
    page = me.post(address, data=data)
    assert page.url.path == f"/contacts/{people['Anna']}" and "doctor, since 2015" in page.text
    assert seen(service, people["Anna"]) == [("Ben", "other", "2015", "")]
    assert me.post(address, data={**data, "kind": "nonsense"}).status_code == 400


def test_on_the_page_with_the_keyboard(browser, service, people):  # noqa: F811
    relate(service, people, "Ben", "child", "Anna", since="2001")
    browser.set_viewport_size({"width": 390, "height": 844})
    browser.goto(f"/contacts/{people['Anna']}")
    browser.get_by_label("Change relationship with Ben").press("Enter")
    form = browser.locator(".surroundings .entry-form")
    kind = form.locator("[name=kind]")
    assert kind.input_value() == "child"
    kind.select_option("cousin")
    form.get_by_role("button", name="Save").press("Enter")
    expect(browser.locator(".surroundings")).to_contain_text("Cousin, since 2001")
    assert seen(service, people["Anna"]) == [("Ben", "cousin", "2001", "")]
