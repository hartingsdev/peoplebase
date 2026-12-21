"""The calendar on the devices announces birthdays in advance."""

from datetime import datetime, timedelta

import pytest
from helpers import CALENDAR, Device
from test_mcp import call_tools

from peoplebase.dav import Dav
from peoplebase.service import ContactService
from peoplebase.store import Store
from peoplebase.vcard import InvalidInput

ACTOR = "Test"


def alarms(event: str) -> list[tuple[int, int]]:
    """(days before the day, hour) of every alarm of an event."""
    lines = event.replace("\r\n ", "").splitlines()
    day = datetime(2001, 3, 10)  # any day: the trigger is relative to the start
    found = []
    for line in lines:
        if line.startswith("TRIGGER"):
            value = line.split(":", 1)[1]
            sign = -1 if value.startswith("-") else 1
            days, hours = _duration(value.lstrip("-"))
            at = day + sign * timedelta(days=days, hours=hours)
            found.append(((day.date() - at.date()).days, at.hour))
    return sorted(found)


def _duration(value: str) -> tuple[int, int]:
    days, _, hours = value.removeprefix("P").partition("T")
    return int(days.rstrip("D") or 0), int(hours.rstrip("H") or 0)


@pytest.fixture
def anna(service):
    return service.create({"first_name": "Anna", "birthday": "1990-05-06"}, ACTOR)


def only_event(device) -> str:
    (event,) = device.events().values()
    return event


def test_a_week_before_and_on_the_day_unless_chosen_otherwise(anna, pc):
    event = only_event(pc)
    assert alarms(event) == [(0, 9), (7, 9)]
    assert event.count("BEGIN:VALARM") == event.count("ACTION:DISPLAY") == 2
    assert "DESCRIPTION:Birthday: Anna (1990)" in event


@pytest.mark.parametrize("days", [[0], [1], [3, 14], [0, 1, 3, 7, 14]])
def test_the_chosen_alarms(service, anna, pc, days):
    service.set_reminders(days)
    assert alarms(only_event(pc)) == [(d, 9) for d in days]


def test_no_alarms_when_switched_off(service, anna, pc):
    service.set_reminders([])
    assert "VALARM" not in only_event(pc)


@pytest.mark.parametrize("days", [[2], [-1], [7, 30], ["soon"]])
def test_other_times_are_refused(service, anna, pc, days):
    with pytest.raises(InvalidInput):
        service.set_reminders(days)
    assert alarms(only_event(pc)) == [(0, 9), (7, 9)]


@pytest.mark.parametrize("birthday", ["--05-06", "2000-02-29", "--02-29"])
def test_birthdays_without_a_year_and_on_29_february(service, pc, birthday):
    service.create({"first_name": "Ben", "birthday": birthday}, ACTOR)
    event = only_event(pc)
    assert alarms(event) == [(0, 9), (7, 9)]
    assert ("BYMONTHDAY=-1" in event) == birthday.endswith("02-29")


def test_changing_the_setting_changes_the_same_events(service, anna, pc):
    token, names, _ = pc.sync(CALENDAR)
    service.set_reminders([3])
    token, changed, gone = pc.sync(CALENDAR, token)
    assert changed == names and gone == set()
    service.set_reminders([3])
    assert pc.sync(CALENDAR, token) == (token, set(), set())


def test_saving_again_leaves_the_calendar_untouched(service, anna, pc):
    token = pc.sync(CALENDAR)[0]
    for _ in range(3):
        service.update(anna, {"birthday": "1990-05-06", "how_met": "Choir"}, None, ACTOR)
    assert pc.sync(CALENDAR)[0] == token


def test_no_alarm_for_somebody_who_has_died(service, anna, pc):
    service.update(anna, {"deceased": True}, None, ACTOR)
    assert "VALARM" not in only_event(pc)
    service.update(anna, {"deceased": False}, None, ACTOR)
    assert alarms(only_event(pc)) == [(0, 9), (7, 9)]


def test_no_alarm_for_somebody_who_is_added_as_deceased(service, pc):
    service.create({"first_name": "Ben", "birthday": "1950-01-01", "deceased": True}, ACTOR)
    assert "VALARM" not in only_event(pc)


def test_undoing_a_death_brings_the_alarm_back(service, anna, pc):
    service.update(anna, {"deceased": True}, None, ACTOR)
    service.restore(service.history(anna)[0]["id"], ACTOR)
    assert alarms(only_event(pc)) == [(0, 9), (7, 9)]


def test_the_setting_survives_a_restart(tmp_path, store):
    password = store.create_key("Phone", "dav")
    service = ContactService(Dav(tmp_path, store), store)
    service.create({"first_name": "Anna", "birthday": "1990-05-06"}, ACTOR)
    service.set_reminders([])
    assert Store(tmp_path).reminders == ()
    assert "VALARM" not in only_event(Device(Dav(tmp_path, Store(tmp_path)), password))


def test_on_the_settings_page(me, service, store):
    page = me.get("/settings").text
    assert 'value="7" checked' in page and 'value="0" checked' in page and 'value="1" checked' not in page
    page = me.post("/settings/reminders", data={"days": ["1", "14"]}).text
    assert store.reminders == (14, 1)
    assert 'value="14" checked' in page and 'value="7" checked' not in page
    me.post("/settings/reminders", data={})
    assert store.reminders == ()
    assert me.post("/settings/reminders", data={"days": "2"}).status_code == 400
    assert store.reminders == ()


def test_an_assistant_can_see_and_change_it(server, store):
    key = store.create_key("Assistant", "api")
    before, _changed, after, refused = call_tools(
        server,
        key,
        ("overview", {}),
        ("set_reminders", {"days_before": [3]}),
        ("overview", {}),
        ("set_reminders", {"days_before": [2]}),
    )
    assert before["reminders"] == [7, 0] and after["reminders"] == [3]
    assert str(refused).startswith("ERROR")
    read_only = store.create_key("Reader", "api-read")
    (answer,) = call_tools(server, read_only, ("set_reminders", {"days_before": []}))
    assert "read-only" in answer
    assert store.reminders == (3,)
