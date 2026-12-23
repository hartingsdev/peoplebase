"""Days that come round every year: events marked so, and the day somebody died if wanted."""

import sqlite3
from contextlib import closing
from datetime import date

import pytest
from helpers import CALENDAR, app_today
from test_mcp import call_tools
from test_reminders import alarms

from peoplebase.vcard import InvalidInput

ACTOR = "Test"
TODAY = date(2026, 12, 20)


@pytest.fixture
def people(service):
    return {
        name: service.create({"first_name": name, "last_name": "Muster"}, ACTOR)
        for name in ("Anna", "Ben", "Cem")
    }


def event(service, uid, title="Wedding", day="2016-12-28", people=(), **more):
    details = {"title": title, "date": day, "yearly": True, "people": list(people), **more}
    service.set_entry(uid, "event", details, ACTOR)
    return service.contact(uid)["entries"]["event"][0]


def summaries(device) -> list[str]:
    lines = (line for e in device.events().values() for line in e.replace("\r\n ", "").splitlines())
    return sorted(line.removeprefix("SUMMARY:") for line in lines if line.startswith("SUMMARY:"))


def coming(service) -> list[tuple]:
    return [
        (c["kind"], c["person"]["first_name"], c["years"], c["date"]) for c in service.home(TODAY)["coming"]
    ]


def test_in_the_calendar_and_on_the_start_page(service, people, pc):
    event(service, people["Anna"])
    ((_, text),) = pc.events().items()
    assert summaries(pc) == ["Wedding: Anna Muster (2016)"]
    assert "DTSTART;VALUE=DATE:20161228" in text and "RRULE:FREQ=YEARLY" in text
    assert alarms(text) == [(0, 9), (7, 9)]
    assert coming(service) == [("event", "Anna", 10, "2026-12-28")]
    assert service.home(TODAY)["coming"][0]["title"] == "Wedding"


def test_the_chosen_reminders_apply(service, people, pc):
    event(service, people["Anna"])
    service.set_reminders([1])
    (text,) = pc.events().values()
    assert alarms(text) == [(1, 9)]


def test_an_event_that_is_not_marked_stays_where_it_is(service, people, pc):
    event(service, people["Anna"], yearly=False)
    assert pc.events() == {} and coming(service) == []


@pytest.mark.parametrize("entered", ["28 December", "28.12.", "December 28", "28. Dezember", "--12-28"])
def test_day_and_month_are_enough(service, people, pc, entered):
    assert event(service, people["Anna"], day=entered)["date"] == "--12-28"
    assert summaries(pc) == ["Wedding: Anna Muster"]
    assert coming(service) == [("event", "Anna", None, "2026-12-28")]


@pytest.mark.parametrize("entered", ["", "2016", "December 2016", "30 February", "soon"])
def test_every_year_needs_day_and_month(service, people, pc, entered):
    with pytest.raises(InvalidInput):
        event(service, people["Anna"], day=entered)
    assert pc.events() == {}


def test_a_single_event_still_needs_the_year(service, people):
    with pytest.raises(InvalidInput):
        event(service, people["Anna"], day="28 December", yearly=False)


def test_29_february(service, people, pc):
    event(service, people["Anna"], day="29 February")
    (text,) = pc.events().values()
    assert "BYMONTHDAY=-1" in text
    assert [c["date"] for c in service.home(date(2027, 2, 1))["coming"]] == ["2027-02-28"]


def test_a_day_that_is_still_to_come(service, people):
    event(service, people["Anna"], day="2027-01-05")
    assert coming(service) == [("event", "Anna", 0, "2027-01-05")]


def test_two_people_appear_exactly_once(service, people, pc):
    event(service, people["Anna"], people=[people["Ben"]])
    assert summaries(pc) == ["Wedding: Anna Muster and Ben Muster (2016)"]
    (found,) = service.home(TODAY)["coming"]
    assert [p["first_name"] for p in [found["person"], *found["people"]]] == ["Anna", "Ben"]
    assert service.contact(people["Ben"])["entries"]["event"][0]["with"] == ["Anna Muster"]


def test_not_a_second_time_as_the_anniversary_of_the_couple(service, people):
    service.set_relationship(people["Anna"], "spouse", people["Ben"], ACTOR, since="2016-12-28")
    event(service, people["Ben"], people=[people["Anna"]])
    assert [c["kind"] for c in service.home(TODAY)["coming"]] == ["event"]


def test_the_owner_is_part_of_it(service, people):
    service.set_me(people["Ben"])
    event(service, people["Ben"], people=[people["Anna"]])
    (found,) = service.home(TODAY)["coming"]
    assert found["person"]["first_name"] == "Anna" and found["people"][0]["uid"] == people["Ben"]


def test_saving_again_duplicates_nothing(service, people, pc):
    e = event(service, people["Anna"])
    token, names, _ = pc.sync(CALENDAR)
    for _ in range(3):
        details = {"title": "Wedding", "date": "28 December 2016", "yearly": True}
        service.set_entry(people["Anna"], "event", details, ACTOR, e["id"])
    assert pc.sync(CALENDAR, token) == (token, set(), set())
    assert len(pc.events()) == len(names) == 1


def test_changing_removing_and_undoing(service, people, pc):
    e = event(service, people["Anna"])
    token, names, _ = pc.sync(CALENDAR)
    details = {"title": "Church wedding", "date": "2016-12-28", "yearly": True}
    service.set_entry(people["Anna"], "event", details, ACTOR, e["id"])
    token, changed, _ = pc.sync(CALENDAR, token)
    assert changed == names and summaries(pc) == ["Church wedding: Anna Muster (2016)"]
    service.remove_entry(people["Anna"], e["id"], ACTOR)
    assert pc.sync(CALENDAR, token)[2] == names
    service.restore(service.history(people["Anna"])[0]["id"], ACTOR)
    assert summaries(pc) == ["Church wedding: Anna Muster (2016)"]


def test_without_the_people_it_leaves_the_calendar(service, people, pc):
    event(service, people["Anna"], people=[people["Ben"]])
    service.delete(people["Ben"], ACTOR)
    assert summaries(pc) == ["Wedding: Anna Muster (2016)"]
    service.delete(people["Anna"], ACTOR)
    assert pc.events() == {}
    service.restore(service.history(people["Anna"])[0]["id"], ACTOR)
    assert summaries(pc) == ["Wedding: Anna Muster (2016)"]


def test_merging_and_undoing_it(service, people, pc):
    event(service, people["Ben"])
    number = service.merge(people["Anna"], people["Ben"], {"first_name": "Anna"}, ACTOR)
    assert summaries(pc) == ["Wedding: Anna Muster (2016)"]
    service.restore(number, ACTOR)
    assert summaries(pc) == ["Wedding: Ben Muster (2016)"]


def test_history_from_before_the_mark_can_still_be_undone(service, people, store):
    service.set_entry(people["Ben"], "event", {"title": "Move"}, ACTOR)
    number = service.merge(people["Anna"], people["Ben"], {"first_name": "Anna"}, ACTOR)
    with closing(sqlite3.connect(store.file)) as db, db:
        db.execute(
            "UPDATE history SET before = json_remove(before, '$.yearly'), after = json_remove(after, '$.yearly')"
            " WHERE kind = 'entry'"
        )
    service.restore(number, ACTOR)
    assert service.contact(people["Ben"])["entries"]["event"][0]["title"] == "Move"


def died(service, uid, day="2020-12-22", **more):
    service.update(uid, {"death_date": day, **more}, None, ACTOR)


def test_the_day_of_death_is_only_shown_if_chosen(service, people, pc):
    died(service, people["Anna"])
    assert pc.events() == {} and coming(service) == []
    service.update(people["Anna"], {"death_yearly": True}, None, ACTOR)
    assert summaries(pc) == ["Anniversary of death: Anna Muster (2020)"]
    # Quietly: no alarm, and no number of years.
    assert "VALARM" not in next(iter(pc.events().values()))
    assert coming(service) == [("death", "Anna", None, "2026-12-22")]
    service.update(people["Anna"], {"deceased": False}, None, ACTOR)
    assert pc.events() == {} and service.contact(people["Anna"])["death_yearly"] is False


def test_undoing_the_choice(service, people, pc):
    died(service, people["Anna"], death_yearly=True)
    assert len(pc.events()) == 1
    service.restore(service.history(people["Anna"])[0]["id"], ACTOR)
    assert pc.events() == {}


@pytest.mark.parametrize("day", ["", "2020", "2020-12"])
def test_the_day_of_death_has_to_be_known(service, people, day):
    with pytest.raises(InvalidInput):
        died(service, people["Anna"], day, deceased=True, death_yearly=True)


def test_removing_the_date_of_death_removes_the_choice(service, people):
    died(service, people["Anna"], death_yearly=True)
    service.update(people["Anna"], {"death_date": ""}, None, ACTOR)
    assert service.contact(people["Anna"])["death_yearly"] is False


def test_in_the_browser(me, service, people, pc):
    path = f"/contacts/{people['Anna']}"
    form = {"kind": "event", "title": "Wedding", "date": "28 December", "yearly": "yes"}
    page = me.post(f"{path}/entries", data={**form, "people": [people["Ben"]]}).text
    assert "every year" in page and "Ben Muster" in page
    assert summaries(pc) == ["Wedding: Anna Muster and Ben Muster"]
    assert "Wedding · Anna and Ben" in me.get("/").text
    refused = me.post(f"{path}/entries", data={**form, "date": "2016"})
    assert refused.status_code == 400 and "day and month" in refused.text


def test_the_day_of_death_in_the_browser(me, service, people):
    path = f"/contacts/{people['Anna']}"
    version = service.contact(people["Anna"])["version"]
    assert 'name="death_yearly"' in me.get(f"{path}/edit").text
    # Today, so that the start page shows it. Four years back keeps 29 February a day.
    died_on = app_today().replace(year=app_today().year - 4)
    form = {
        "first_name": "Anna",
        "last_name": "Muster",
        "deceased": "yes",
        "death_date": died_on.isoformat(),
        "death_yearly": "yes",
        "version": version,
    }
    me.post(f"{path}/edit", data=form)
    assert service.contact(people["Anna"])["death_yearly"] is True
    assert "Anniversary of Anna’s death" in me.get("/").text


def test_for_an_assistant(server, store, service, people, pc):
    key = store.create_key("Assistant", "api")
    soon = app_today().strftime("--%m-%d")
    details = {"title": "Wedding", "date": soon, "yearly": True, "people": [people["Ben"]]}
    saved, overview = call_tools(
        server,
        key,
        ("set_entry", {"uid": people["Anna"], "kind": "event", "details": details}),
        ("overview", {}),
    )
    assert saved["entries"]["event"][0]["yearly"] is True
    assert [c["title"] for c in overview["coming"] if c["kind"] == "event"] == ["Wedding"]
    version = service.contact(people["Cem"])["version"]
    fields = {"death_date": "2020-05-06", "death_yearly": True}
    (changed,) = call_tools(
        server, key, ("update_contact", {"uid": people["Cem"], "version": version, "fields": fields})
    )
    assert changed["death_yearly"] is True
    assert "Anniversary of death: Cem Muster (2020)" in summaries(pc)
