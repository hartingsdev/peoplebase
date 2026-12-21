"""Today is the day in `TIMEZONE`, wherever the clock of the computer is set to."""

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from helpers import app_today

from peoplebase.store import TIMEZONE

ACTOR = "Test"


@pytest.fixture
def elsewhere(monkeypatch):
    """The clock of the computer shows another day than the one in `TIMEZONE`, whenever the test runs.
    The first zone is 13 or 14 hours behind Germany, the second 12 or 13 hours ahead."""
    zone = next(
        z for z in ("Etc/GMT+12", "Pacific/Kiritimati") if datetime.now(ZoneInfo(z)).date() != app_today()
    )
    monkeypatch.setenv("TZ", zone)
    time.tzset()
    assert datetime.now().astimezone().date() != datetime.now(TIMEZONE).date()
    yield
    monkeypatch.undo()
    time.tzset()


def test_a_moment_without_a_date_is_from_today(service, elsewhere):
    uid = service.create({"first_name": "Anna"}, ACTOR)
    service.set_entry(uid, "moment", {"text": "Coffee"}, ACTOR)
    assert service.contact(uid)["entries"]["moment"][0]["date"] == app_today().isoformat()


def test_the_last_day_of_a_relationship_still_counts(service, elsewhere):
    anna, ben, cem = (service.create({"first_name": n}, ACTOR) for n in ("Anna", "Ben", "Cem"))
    service.set_relationship(anna, "friend", ben, ACTOR, until=app_today().isoformat())
    service.set_relationship(anna, "friend", cem, ACTOR, until=(app_today() - timedelta(days=1)).isoformat())
    ended = {r["uid"]: r["ended"] for r in service.contact(anna)["relationships"]}
    assert ended == {ben: False, cem: True}


def test_the_export_is_named_after_today(me, elsewhere):
    name = me.get("/export").headers["Content-Disposition"]
    assert f"peoplebase-{app_today():%Y-%m-%d}.zip" in name
