"""A device that dismisses a birthday reminder uploads the event, although the calendar is read-only."""

import pytest
from helpers import CALENDAR, vcard

SEEN = "20261222T133629Z"


@pytest.fixture
def path(dav, store, pc):
    """The event of one birthday, announced on the day and a week before."""
    store.set_reminders((0, 7))
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1968-01-07"), new=True)
    (event,) = pc.sync(CALENDAR)[1]
    return event


def dismissed(event, seen=SEEN):
    """As eM Client sends it back: rewritten, with a note on each alarm."""
    note = f"X-MOZ-LASTACK:{seen}\r\nACKNOWLEDGED:{seen}\r\nX-WR-ALARMUID:made-up-id\r\nEND:VALARM"
    return (
        event.replace("-//Peoplebase//Birthdays//EN", "-//MailClient.VObject/11.0//EN")
        .replace("TRIGGER:-P", "TRIGGER;RELATED=START:-P")
        .replace("TRIGGER:PT", "TRIGGER;RELATED=START:PT")
        .replace("END:VALARM", note)
    )


def upload(device, path, text):
    return device.http.put(path, content=text.encode(), headers={"Content-Type": "text/calendar"})


def test_a_dismissed_reminder_is_accepted_and_remembered(pc, phone, path):
    token = phone.sync(CALENDAR)[0]
    response = upload(pc, path, dismissed(pc.get(path).text))
    assert response.status_code == 204
    assert "ETag" not in response.headers  # what is stored differs, the device has to read it again
    stored = phone.get(path).text
    assert stored.count(f"ACKNOWLEDGED:{SEEN}") == 2
    assert stored.count(f"X-MOZ-LASTACK:{SEEN}") == 2
    assert "Peoplebase" in stored and "RELATED" not in stored  # nothing else of the upload
    assert phone.sync(CALENDAR, token)[1] == {path}


def test_the_note_survives_computing_the_calendar_again(dav, pc, path):
    upload(pc, path, dismissed(pc.get(path).text))
    pc.put("a1.vcf", vcard("a1", "Anne", "Muster", "BDAY:1968-01-07"), etag=pc.etag("a1.vcf"))
    dav.sync_birthdays()
    stored = pc.get(path).text
    assert "Anne Muster" in stored
    assert stored.count(f"ACKNOWLEDGED:{SEEN}") == 2


def test_a_later_note_replaces_the_earlier_one(pc, path):
    original = pc.get(path).text
    upload(pc, path, dismissed(original))
    upload(pc, path, dismissed(original, "20270107T085900Z"))
    stored = pc.get(path).text
    assert SEEN not in stored
    assert stored.count("ACKNOWLEDGED:20270107T085900Z") == 2


@pytest.mark.parametrize(
    "old, new",
    [("Muster", "Other"), ("DTSTART;VALUE=DATE:19680107", "DTSTART;VALUE=DATE:19680108")],
)
def test_changing_day_or_title_stays_forbidden(pc, path, old, new):
    original = pc.get(path).text
    assert upload(pc, path, dismissed(original).replace(old, new)).status_code == 403
    assert pc.get(path).text == original


def test_adding_and_deleting_events_stays_forbidden(pc, path):
    text = dismissed(pc.get(path).text)
    assert upload(pc, CALENDAR + "new.ics", text).status_code == 403
    assert pc.delete(path).status_code == 403
    assert upload(pc, path, "not a calendar").status_code == 403


def test_a_wrong_password_changes_nothing(dav, pc, path):
    from helpers import Device

    original = pc.get(path).text
    assert upload(Device(dav, "wrong"), path, dismissed(original)).status_code == 401
    assert pc.get(path).text == original
