"""Deleting for good: nothing is left of a person, and everyone else keeps what is theirs."""

import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from helpers import ADDRESS_BOOK, vcard
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_photo_history import FORMS, IMAGE, rows

from peoplebase.dates import format_date
from peoplebase.service import NotFound
from peoplebase.store import TIMEZONE
from peoplebase.vcard import InvalidInput

ACTOR = "Test"
UID = 'zora"ü-4711'  # is written differently in JSON
NAME = "Zoraida"


@pytest.fixture
def zora(pc):
    """Comes from a device, so the file and Radicale's caches are named after the UID."""
    card = vcard(UID, NAME, "Quux", "BDAY:1990-05-06", "NOTE:Tea", FORMS["vCard 3"])
    assert pc.put("zora-4711.vcf", card, new=True).status_code == 201
    return UID


@pytest.fixture
def others(service):
    return [service.create({"first_name": n}, ACTOR) for n in ("Ben", "Cem")]


def moment(service, owner, people, title="Picnic", number=None):
    details = {"title": title, "date": "2026-07-04", "people": people}
    service.set_entry(owner, "moment", details, ACTOR, number)
    return service.contact(owner)["entries"]["moment"][0]["id"]


def traces(folder, *words):
    """Files that contain one of the words, in their name or anywhere in their bytes."""
    found = set()
    for file in folder.rglob("*"):
        content = file.read_bytes() if file.is_file() else b""
        if any(w in file.name or w.encode() in content for w in words):
            found.add(str(file.relative_to(folder)))
    return found


def test_only_for_contacts_that_are_already_deleted(service, zora, others):
    with pytest.raises(InvalidInput):
        service.erase(zora)
    with pytest.raises(NotFound):
        service.erase("unknown")
    assert service.deleted_contacts() == []
    service.delete(zora, ACTOR)
    (deleted,) = service.deleted_contacts()
    assert (deleted["uid"], deleted["name"]) == (zora, f"{NAME} Quux")
    service.restore(service.history(zora)[0]["id"], ACTOR)
    assert service.deleted_contacts() == []
    with pytest.raises(InvalidInput):
        service.erase(zora)


def test_nothing_is_left_in_the_data_folder(tmp_path, service, store, zora, others, pc, phone):
    ben, cem = others
    for device in (pc, phone):
        device.contacts(), device.events()
    service.update(zora, {"how_met": f"{NAME} sang", "job": "Pilot"}, None, ACTOR)
    service.set_me(zora)
    service.set_relationship(zora, "parent", ben, ACTOR)
    service.update(ben, {"met_through": zora, "food": "Soup"}, None, ACTOR)
    service.set_entry(zora, "gift", {"title": f"Book for {NAME}"}, ACTOR)
    moment(service, zora, [ben, cem])
    (tmp_path / "peoplebase.sqlite.v1").write_bytes(store.file.read_bytes())  # kept by an update
    service.delete(zora, ACTOR)
    pc.contacts(), pc.events()
    hashed = hashlib.sha256(zora.encode()).hexdigest()[:32]
    words = (zora, json.dumps(zora, ensure_ascii=False)[1:-1], "zora-4711", NAME, IMAGE[:40], hashed)
    assert len(traces(tmp_path, *words)) > 3
    service.erase(zora)
    assert traces(tmp_path, *words) == set()
    assert service.deleted_contacts() == [] and store.me() == ""
    with pytest.raises(NotFound):
        service.erase(zora)
    pc.contacts(), pc.events(), service.export(), service.history()
    assert traces(tmp_path, *words) == set()


def test_others_keep_their_moments_and_undoing_brings_nobody_back(service, store, zora, others):
    ben, cem = others
    shared = moment(service, zora, [ben, cem])
    moment(service, ben, [cem, zora], "Barbecue", shared)
    service.set_entry(cem, "moment", {"title": "Swim", "people": [zora]}, ACTOR)
    swim = service.contact(cem)["entries"]["moment"][0]["id"]
    moment(service, zora, [], "Alone")
    service.delete(zora, ACTOR)
    service.erase(zora)
    stored = {e["id"]: e for e in store.entries()}
    assert stored.keys() == {shared, swim}
    assert {stored[shared]["uid"], *stored[shared]["people"]} == {ben, cem}
    assert (stored[swim]["uid"], stored[swim]["people"]) == (cem, [])
    texts = [e["text"] for e in service.history(ben)]
    assert texts == ["Moment changed: Barbecue", "Moment added: Picnic", "Contact added"]
    service.restore(service.history(ben)[0]["id"], ACTOR)
    (seen,) = service.contact(ben)["entries"]["moment"]
    assert (seen["title"], seen["with"]) == ("Picnic", ["Cem"])
    assert zora not in str(store.entries()) + str(store.history(limit=1000))


def test_changes_that_were_only_about_them_leave_the_history(service, zora, others):
    ben, cem = others
    number = moment(service, ben, [cem])
    moment(service, ben, [cem, zora], number=number)
    moment(service, cem, [ben], number=number)
    service.set_relationship(zora, "parent", ben, ACTOR)
    service.update(ben, {"met_through": zora}, None, ACTOR)
    service.update(ben, {"met_through": "", "food": "Soup"}, None, ACTOR)
    service.delete(zora, ACTOR)
    service.erase(zora)
    assert [e["text"] for e in service.history(ben)] == [
        "Changed: Food",
        "Moment added: Picnic",
        "Contact added",
    ]
    service.restore(service.history(ben)[0]["id"], ACTOR)
    assert service.contact(ben)["met_through"] == service.contact(ben)["food"] == ""


def test_extras_relationships_and_me_of_others_stay(service, store, zora, others):
    ben, cem = others
    service.set_me(ben)
    service.set_relationship(ben, "friend", cem, ACTOR)
    service.update(cem, {"met_through": ben}, None, ACTOR)
    service.delete(zora, ACTOR)
    service.erase(zora)
    assert store.me() == ben and len(store.relationships()) == 1
    assert service.contact(cem)["met_through"] == ben
    assert service.history(cem)[0]["text"] == "Changed: Met through"


def test_a_photo_others_have_too_stays(service, store, zora, pc):
    pc.put("b2.vcf", vcard("b2", "Ben", "Muster", FORMS["vCard 3"]), new=True)
    service.delete(zora, ACTOR)
    service.erase(zora)
    assert rows(store, "SELECT count(*) FROM photo") == [(1,)]
    assert IMAGE[:40] in store.history("b2")[0]["after"].replace("\r\n ", "")
    service.delete("b2", ACTOR)
    service.erase("b2")
    assert (
        rows(store, "SELECT count(*) FROM photo")
        == rows(store, "SELECT count(*) FROM history_photo")
        == [(0,)]
    )


def test_numbers_in_the_history_are_not_used_again(service, zora, others):
    """Otherwise "Undo" on a page from before would undo something else."""
    service.delete(zora, ACTOR)
    last = service.history()[0]["id"]
    service.erase(zora)
    service.update(others[0], {"job": "Pilot"}, None, ACTOR)
    assert service.history()[0]["id"] > last


def test_devices_compare_everything_once_and_then_go_on(service, zora, others, pc, phone):
    etags = {name: pc.get(name).headers["ETag"] for name in pc.contacts()}
    token, *_ = phone.sync(ADDRESS_BOOK)
    service.delete(zora, ACTOR)
    service.erase(zora)
    request = (
        f'<D:sync-collection xmlns:D="DAV:"><D:sync-token>{token}</D:sync-token>'
        "<D:sync-level>1</D:sync-level><D:prop><D:getetag/></D:prop></D:sync-collection>"
    )
    response = phone.http.request("REPORT", ADDRESS_BOOK, content=request)
    assert response.status_code == 403 and "valid-sync-token" in response.text
    token, names, _ = phone.sync(ADDRESS_BOOK)
    assert len(names) == 2 and ADDRESS_BOOK + "zora-4711.vcf" not in names
    assert all(pc.get(name).headers["ETag"] == etags[name] for name in names)
    service.update(others[0], {"job": "Pilot"}, None, ACTOR)
    assert len(phone.sync(ADDRESS_BOOK, token)[1]) == 1


# --- In the browser ---


def test_the_page_offers_it_without_javascript(me, service, zora):
    assert "Deleted contacts" not in me.get("/history").text
    service.delete(zora, ACTOR)
    page = me.get("/history").text
    assert "Deleted contacts" in page and "can’t be undone" in page and f"Erase {NAME} Quux for good" in page
    (address,) = {part.split('"')[0] for part in page.split('action="') if "/erase" in part.split('"')[0]}
    response = me.post(address)
    assert response.url.path == "/history" and f"{NAME} Quux has been erased for good." in response.text
    page = me.get("/history").text
    assert NAME not in page and "Deleted contacts" not in page
    assert me.post(address).status_code == 404


def test_erasing_by_hand(browser, service, zora):  # noqa: F811
    service.delete(zora, ACTOR)
    browser.goto("/history")
    browser.get_by_text("Deleted contacts").click()
    button = browser.get_by_role("button", name=f"Erase {NAME} Quux for good")
    expect(button).to_be_hidden()
    browser.get_by_text("Delete for good", exact=True).click()
    button.click()
    expect(browser.get_by_role("status")).to_contain_text("has been erased for good.")
    assert service.deleted_contacts() == []


# --- After 30 days it happens by itself ---


def test_a_contact_deleted_30_days_ago_is_erased_by_itself(service, store):
    old = service.create({"first_name": "Old"}, "Test")
    service.create({"first_name": "Stays"}, "Test")
    service.delete(old, "Test")
    (deleted,) = service.deleted_contacts()
    soon = datetime.fromisoformat(deleted["time"]) + timedelta(days=30)
    assert deleted["erased_on"] == soon.astimezone(TIMEZONE).date().isoformat()
    service.erase_expired(soon - timedelta(minutes=1))
    assert len(service.deleted_contacts()) == 1
    service.erase_expired(soon + timedelta(minutes=1))
    assert service.deleted_contacts() == [] and [k["name"] for k in service.contacts()] == ["Stays"]
    assert old not in {e["uid"] for e in store.history()}


def test_the_page_says_when_it_happens(me, service):
    uid = service.create({"first_name": "Old"}, "Test")
    service.delete(uid, "Test")
    day = service.deleted_contacts()[0]["erased_on"]
    assert f"erased for good on {format_date(day)}" in me.get("/history").text


def test_the_app_erases_every_account_while_it_runs(accounts, service):
    from peoplebase.app import erase_expired_everywhere

    uid = service.create({"first_name": "Old"}, "Test")
    service.delete(uid, "Test")
    erase_expired_everywhere(accounts, datetime.now(UTC) + timedelta(days=31))
    assert service.deleted_contacts() == []
