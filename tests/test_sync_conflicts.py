"""A device changed a contact while it was offline, and somebody else changed it too in the meantime.

What can be joined is joined. What contradicts each other waits for the owner, nothing is lost."""

import pytest
from helpers import ADDRESS_BOOK, CALENDAR, field, vcard
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase.dav import Conflict
from peoplebase.service import NotFound
from peoplebase.store import BROWSER

CARD = ADDRESS_BOOK + "a1.vcf"


@pytest.fixture
def offline(pc):
    """The contact as the device last saw it, and its ETag then."""
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:012", "X-CUSTOM:kept"), new=True)
    return pc.etag("a1.vcf")


def test_changes_to_different_fields_are_joined(pc, offline, service, store):
    service.update("a1", {"note": "From the browser"}, None, BROWSER)
    sent = vcard("a1", "Anna", "Muster", "TEL:111", "X-CUSTOM:kept")
    response = pc.put("a1.vcf", sent, etag=offline)
    assert response.status_code in (201, 204)
    assert "etag" not in {name.lower() for name in response.headers}  # so that it loads the joined card
    text = pc.get(CARD).text
    assert field(text, "TEL") == "111" and field(text, "NOTE") == "From the browser"
    assert field(text, "X-CUSTOM") == "kept"
    last, edit = store.history("a1")[:2]
    assert last["actor"] == "eM Client" and "TEL:012" in last["before"] and "TEL:111" in last["after"]
    assert edit["actor"] == BROWSER and last["before"] == edit["after"]
    assert store.conflicts() == []


def test_the_joined_card_reaches_the_birthday_calendar(pc, offline, service):
    service.update("a1", {"note": "From the browser"}, None, BROWSER)
    pc.put(
        "a1.vcf", vcard("a1", "Anna", "Muster", "TEL:012", "X-CUSTOM:kept", "BDAY:1990-05-06"), etag=offline
    )
    assert len(pc.events()) == 1 and pc.sync(CALENDAR)[1]


def test_unknown_fields_of_both_sides_survive(pc, offline, service):
    service.update("a1", {"note": "From the browser"}, None, BROWSER)
    sent = vcard("a1", "Anna", "Muster", "TEL:012", "X-CUSTOM:changed", "X-ONLY-HERE;X-KIND=b:new")
    assert pc.put("a1.vcf", sent, etag=offline).status_code in (201, 204)
    text = pc.get(CARD).text
    assert field(text, "X-CUSTOM") == "changed" and "X-ONLY-HERE;X-KIND=b:new" in text
    assert field(text, "NOTE") == "From the browser"


def test_a_label_moves_together_with_its_number(pc, service):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "item1.TEL:012", "item1.X-ABLabel:Garden"), new=True)
    old = pc.etag("a1.vcf")
    service.update("a1", {"note": "Tea"}, None, BROWSER)
    sent = vcard("a1", "Anna", "Muster", "item1.TEL:111", "item1.X-ABLabel:Workshop")
    assert pc.put("a1.vcf", sent, etag=old).status_code in (201, 204)
    phones = service.contact("a1")["phones"]
    assert phones == [{"value": "111", "label": "Workshop"}]


def test_the_same_change_on_both_sides_is_no_conflict(pc, offline, service, store):
    service.update("a1", {"phones": [{"value": "111", "label": ""}]}, None, BROWSER)
    sent = vcard("a1", "Anna", "Muster", "TEL:111", "X-CUSTOM:kept")
    assert pc.put("a1.vcf", sent, etag=offline).status_code in (201, 204)
    assert store.conflicts() == []


def test_the_same_field_changed_differently_is_kept_as_a_conflict(pc, offline, service, store):
    service.update("a1", {"phones": [{"value": "999", "label": ""}]}, None, BROWSER)
    entries = len(store.history())
    sent = vcard("a1", "Anna", "Muster", "TEL:111", "X-CUSTOM:kept")
    assert pc.put("a1.vcf", sent, etag=offline).status_code == 412
    assert field(pc.get(CARD).text, "TEL") == "999" and len(store.history()) == entries
    (c,) = store.conflicts()
    assert (c["uid"], c["actor"]) == ("a1", "eM Client")
    assert "TEL:111" in c["card"] and "TEL:012" in c["base"]


def test_without_the_version_it_started_from_nothing_is_guessed(pc, offline, service, store):
    service.update("a1", {"note": "From the browser"}, None, BROWSER)
    sent = vcard("a1", "Anna", "Muster", "TEL:111")
    assert pc.put("a1.vcf", sent, etag='"unknown"').status_code == 412
    assert field(pc.get(CARD).text, "TEL") == "012"
    (c,) = store.conflicts()
    assert "TEL:111" in c["card"] and c["base"] is None


def test_the_same_version_sent_again_is_kept_once(pc, offline, service, store):
    service.update("a1", {"phones": [{"value": "999", "label": ""}]}, None, BROWSER)
    sent = vcard("a1", "Anna", "Muster", "TEL:111")
    for _ in range(3):
        assert pc.put("a1.vcf", sent, etag=offline).status_code == 412
    assert len(store.conflicts()) == 1


def test_the_device_is_named_by_its_app_password(phone, pc, offline, service, store):
    service.update("a1", {"phones": [{"value": "999", "label": ""}]}, None, BROWSER)
    phone.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:111"), etag=offline)
    assert [c["actor"] for c in store.conflicts()] == ["Phone"]
    assert [c["device"] for c in service.contact("a1")["conflicts"]] == ["Phone"]


# --- Choosing in the browser ----------------------------------------------


@pytest.fixture
def conflict(pc, offline, service, store):
    """Number and note were changed here, number and job on the device."""
    service.update("a1", {"phones": [{"value": "999", "label": ""}], "note": "Here"}, None, BROWSER)
    sent = vcard("a1", "Anna", "Muster", "TEL:111", "X-CUSTOM:kept", "TITLE:Pilot")
    assert pc.put("a1.vcf", sent, etag=offline).status_code == 412
    return store.conflicts()[0]["id"]


def test_only_what_differs_is_offered(service, conflict):
    c = service.conflict("a1", conflict)
    assert c["device"] == "eM Client"
    rows = {r["key"]: (r["label"], r["here"], r["there"]) for r in c["rows"]}
    assert rows == {
        "phones": ("Phone", ["999"], ["111"]),
        "note": ("Note", ["Here"], []),
        "job": ("Job", [], ["Pilot"]),
    }


def test_choosing_field_by_field(service, store, conflict):
    version = service.contact("a1")["version"]
    service.resolve_conflict("a1", conflict, {"phones", "job"}, version, BROWSER)
    k = service.contact("a1")
    assert (k["phones"][0]["value"], k["job"], k["note"]) == ("111", "Pilot", "Here")
    assert field(service.dav.cards()["a1"][2], "X-CUSTOM") == "kept"
    assert store.conflicts() == [] and k["conflicts"] == []
    last = store.history("a1")[0]
    assert last["actor"] == BROWSER and "TEL:999" in last["before"] and "TEL:111" in last["after"]
    service.restore(last["id"], BROWSER)
    assert service.contact("a1")["phones"][0]["value"] == "999"


def test_a_changed_contact_is_not_overwritten_with_old_choices(service, store, conflict):
    version = service.contact("a1")["version"]
    service.update("a1", {"note": "Even newer"}, None, BROWSER)
    with pytest.raises(Conflict):
        service.resolve_conflict("a1", conflict, {"phones"}, version, BROWSER)
    assert len(store.conflicts()) == 1


def test_keeping_everything_here_settles_it_without_a_change(service, store, conflict):
    text = service.dav.cards()["a1"][2]
    entries = len(store.history())
    service.resolve_conflict("a1", conflict, set(), None, BROWSER)
    assert store.conflicts() == [] and service.dav.cards()["a1"][2] == text
    assert len(store.history()) == entries
    with pytest.raises(NotFound):
        service.conflict("a1", conflict)


def test_several_conflicts_for_one_contact(phone, service, store, conflict):
    phone.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:222"), etag='"old"')
    first, second = (c["id"] for c in store.conflicts())
    assert [c["device"] for c in service.contact("a1")["conflicts"]] == ["eM Client", "Phone"]
    service.resolve_conflict("a1", second, {"phones"}, None, BROWSER)
    assert service.contact("a1")["phones"][0]["value"] == "222"
    assert [c["id"] for c in store.conflicts()] == [first]
    assert {r["key"] for r in service.conflict("a1", first)["rows"]} >= {"phones", "job"}


def test_a_conflict_belongs_to_its_contact(service, conflict):
    service.create({"first_name": "Ben"}, BROWSER)
    other = next(k["uid"] for k in service.contacts() if k["uid"] != "a1")
    with pytest.raises(NotFound):
        service.conflict(other, conflict)
    with pytest.raises(NotFound):
        service.resolve_conflict(other, conflict, set(), None, BROWSER)


def test_erasing_a_contact_erases_its_conflicts(service, store, conflict):
    service.delete("a1", BROWSER)
    service.erase("a1")
    assert store.conflicts() == []


def test_choosing_without_javascript(me, service, store, conflict):
    contact = me.get("/contacts/a1").text
    assert "eM Client sent" not in contact and "A device sent a different version of this contact." in contact
    home = me.get("/").text
    assert (
        "sent a different version" not in home
        and "Some changes from your devices need your decision." in home
    )
    page = me.get(f"/contacts/a1/conflicts/{conflict}")
    assert page.status_code == 200 and "999" in page.text and "111" in page.text and "Pilot" in page.text
    assert "From eM Client" in page.text
    version = service.contact("a1")["version"]
    old = me.post(f"/contacts/a1/conflicts/{conflict}", data={"version": "1", "phones": "device"})
    assert old.status_code == 409 and len(store.conflicts()) == 1
    done = me.post(
        f"/contacts/a1/conflicts/{conflict}",
        data={"version": version, "phones": "device", "note": "here", "job": "here"},
    )
    assert done.url.path == "/contacts/a1" and "Saved" in done.text
    k = service.contact("a1")
    assert (k["phones"][0]["value"], k["job"], k["note"]) == ("111", "", "Here")
    assert store.conflicts() == []


def test_no_button_throws_the_version_of_the_device_away(me, store, conflict):
    """Saving with everything on "Here" keeps the contact as it is. A second button for that misled."""
    assert "Keep everything as it is" not in me.get(f"/contacts/a1/conflicts/{conflict}").text
    assert me.post(f"/contacts/a1/conflicts/{conflict}/dismiss").status_code in (404, 405)
    assert len(store.conflicts()) == 1


def test_lines_that_are_the_same_on_both_sides_step_back(me, pc, service, store):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:012", "TEL:0555"), new=True)
    old = pc.etag("a1.vcf")
    service.update(
        "a1", {"phones": [{"value": "999", "label": ""}, {"value": "0555", "label": ""}]}, None, BROWSER
    )
    assert pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:111", "TEL:0555"), etag=old).status_code == 412
    page = me.get(f"/contacts/a1/conflicts/{store.conflicts()[0]['id']}").text
    assert page.count('<span class="same">0555</span>') == 2
    assert "<b>999</b>" in page and "<b>111</b>" in page


def test_choosing_by_hand(browser, service, conflict):  # noqa: F811
    browser.goto("/contacts/a1")
    browser.get_by_role("link", name="Choose what to keep").click()
    browser.get_by_role("group", name="Job").get_by_label("Pilot").check()
    browser.get_by_role("button", name="Save").click()
    expect(browser.locator(".success")).to_be_visible()
    assert service.contact("a1")["job"] == "Pilot"


# --- Hard to miss ---


def test_an_open_conflict_is_hard_to_miss(me, conflict):
    contact = me.get("/contacts/a1").text
    assert 'class="conflict-alert"' in contact and 'role="alert"' not in contact
    home = me.get("/").text
    assert 'class="conflict-alert"' in home and 'href="/people?view=conflicts"' in home
    people = me.get("/people").text
    assert 'href="/people?view=conflicts"' in people  # in the menu
    assert people.count('class="warn-mark"') == 1  # at the end of Anna's row, where "skip" sits elsewhere
    assert '</a><span class="warn-mark"' in people
    listed = me.get("/people?view=conflicts").text
    # The list opens the contact as usual, its warning leads on to the choice.
    assert 'href="/contacts/a1?view=conflicts"' in listed and "/contacts/a1/conflicts/" not in listed


def test_no_conflicts_no_menu_entry(me, service):
    service.create({"first_name": "Ben"}, "Test")
    page = me.get("/people").text
    assert "view=conflicts" not in page and "warn-mark" not in page
