"""Archived people are history: out of the way, but nothing about them is lost."""

from datetime import date

import pytest
from helpers import field

from peoplebase.store import BROWSER
from peoplebase.vcard import InvalidInput

TODAY = date(2026, 5, 1)


def new(service, first_name, **fields):
    return service.create({"first_name": first_name, **fields}, BROWSER, today=TODAY)


@pytest.fixture
def old(service):
    uid = new(service, "Olga", birthday="1980-05-03", phones=[{"value": "5550001", "label": ""}])
    service.set_entry(uid, "moment", {"value": "meetup", "date": "2025-05-01"}, BROWSER)
    return uid


def names(contacts):
    return [k["name"] for k in contacts]


def test_an_archived_contact_is_in_no_list_and_not_on_the_devices(pc, service, old):
    new(service, "Ben")
    service.archive(old, BROWSER)
    assert names(service.contacts()) == ["Ben"]
    assert names(service.contacts(archived=True)) == ["Olga"]
    assert names(service.contacts_to_complete()) == ["Ben"]
    assert service.upcoming_birthdays(today=TODAY) == []
    home = service.home(TODAY)
    assert home["moments"] == [] and home["coming"] == [] and home["quiet"] == [] and home["look_back"] == []
    assert len(pc.contacts()) == 1 and pc.events() == {}
    assert service.circles()[0][1] == 0


def test_the_search_finds_them_marked_and_last(service, old):
    new(service, "Olgalina")
    new(service, "Volga")
    service.archive(old, BROWSER)
    found = service.contacts("olga")
    assert names(found) == ["Olgalina", "Volga", "Olga"]
    assert [k["archived"] for k in found] == [False, False, True]


def test_bringing_back_restores_what_was_there(pc, service, old):
    before, card, events = service.contact(old), pc.contacts(), pc.events()
    service.archive(old, BROWSER)
    service.archive(old, BROWSER, False)
    after = service.contact(old)
    assert {**after, "version": ""} == {**before, "version": ""}
    assert pc.contacts() == card and pc.events() == events


def test_archiving_can_be_undone_from_the_history(pc, service, old):
    service.archive(old, BROWSER)
    line = service.history(old)[0]
    assert line["text"] == "Changed: Archived"
    service.restore(line["id"], BROWSER)
    assert names(service.contacts()) == ["Olga"] and len(pc.contacts()) == 1


def test_moments_and_relationships_stay_on_other_pages(service, old):
    ben = new(service, "Ben")
    service.set_relationship(old, "friend", ben, BROWSER)
    service.add_moment([ben, old], {"value": "meetup", "date": "2026-04-30"}, BROWSER)
    service.archive(old, BROWSER)
    k = service.contact(ben)
    assert [r["name"] for r in k["relationships"]] == ["Olga"]
    assert k["entries"]["moment"][0]["with"] == ["Olga"]
    [moment] = service.home(TODAY)["moments"]
    assert [p["name"] for p in moment["people"]] == ["Ben"]


def test_in_the_network_only_those_who_connect_others_stay(service, old):
    ben, cleo = new(service, "Ben"), new(service, "Cleo")
    service.set_relationship(old, "friend", ben, BROWSER)
    service.archive(old, BROWSER)
    data = service.network()
    assert names(data["people"]) == [] and data["edges"] == []
    assert names(data["alone"]) == ["Ben", "Cleo"]
    service.set_relationship(old, "friend", cleo, BROWSER)
    data = service.network()
    assert names(data["people"]) == ["Ben", "Cleo", "Olga"] and len(data["edges"]) == 2
    assert [p["archived"] for p in data["people"]] == [False, False, True]


def test_the_export_includes_them_marked(service, old):
    import io
    import json
    import zipfile

    service.archive(old, BROWSER)
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        [k] = json.loads(z.read("contacts.json"))["contacts"]
        assert b"Olga" in z.read("contacts.vcf")
    assert k["archived"] is True


def test_you_can_not_archive_yourself(service, old):
    service.set_me(old)
    with pytest.raises(InvalidInput):
        service.archive(old, BROWSER)


# --- Together with reminders, yearly days, last contact and promises ---


def test_yearly_days_follow_the_calendar_choice(pc, service):
    anna, ben = new(service, "Anna"), new(service, "Ben")
    service.set_entry(
        anna, "event", {"title": "Wedding", "date": "2016-12-28", "yearly": True, "people": [ben]}, BROWSER
    )
    service.update(anna, {"deceased": True, "death_date": "2020-03-04", "death_yearly": True}, None, BROWSER)
    assert len(pc.events()) == 2
    service.archive(ben, BROWSER)
    titles = [field(text, "SUMMARY") for text in pc.events().values()]
    assert any("Wedding: Anna" in t and "Ben" not in t for t in titles)
    service.archive(anna, BROWSER)
    assert pc.events() == {}
    service.archive(anna, BROWSER, False)
    assert len(pc.events()) == 2


def test_last_contact_order_and_promises_leave_out_archived(service, old):
    ben = new(service, "Ben")
    service.set_entry(ben, "moment", {"value": "meetup", "date": "2025-01-01"}, BROWSER)
    service.set_entry(ben, "promise", {"title": "Send the photos"}, BROWSER)
    service.set_entry(old, "promise", {"title": "Call back"}, BROWSER)
    assert names(service.contacts(by="last_contact")) == ["Ben", "Olga"]
    assert [p["title"] for p in service.promises()] == ["Send the photos", "Call back"]
    service.archive(old, BROWSER)
    assert names(service.contacts(by="last_contact")) == ["Ben"]
    assert [p["title"] for p in service.promises()] == ["Send the photos"]
    assert [p["title"] for p in service.home(TODAY)["promises"]] == ["Send the photos"]


def test_the_calendar_page_leaves_out_archived_only(service, old):
    ben = new(service, "Ben", birthday="1990-05-10")
    service.update(ben, {"no_birthday_event": True}, None, BROWSER)
    assert names(service.birthdays_in(2026, 5)) == ["Olga", "Ben"]
    service.archive(old, BROWSER)
    # Leaving someone out of the calendar of the devices doesn't hide them in the app.
    assert names(service.birthdays_in(2026, 5)) == ["Ben"]
