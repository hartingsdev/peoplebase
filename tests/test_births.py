"""Birthdays that are only partly known, and dates that can't be."""

import io
import json
import zipfile
from datetime import date

import pytest
from helpers import ADDRESS_BOOK, field, read_form, vcard
from playwright.sync_api import expect, sync_playwright
from source_texts import visible
from test_interface import browser  # noqa: F401
from test_mcp import call_tools, key  # noqa: F401

from peoplebase.store import NO_EXTRAS
from peoplebase.vcard import InvalidInput, apply
from peoplebase.web import age

ACTOR = "Test"
TODAY = date(2026, 12, 20)
PARTIAL = ("1980", "1980-05", "~1980")


@pytest.fixture
def anna(service):
    return service.create({"first_name": "Anna"}, ACTOR)


def changes(service, uid):
    return [e["text"] for e in service.history(uid)]


# --- Only partly known ---


@pytest.mark.parametrize("known", PARTIAL)
def test_a_partly_known_birthday_stays_in_the_app(service, pc, anna, known):
    etag = next(iter(pc.contacts()))
    before = pc.get(etag).headers["ETag"]
    k = service.update(anna, {"birthday": known}, None, ACTOR)
    assert k["birthday"] == known and "born" not in k
    assert pc.get(etag).headers["ETag"] == before and field(pc.get(etag).text, "BDAY") is None
    assert pc.events() == {}
    assert service.upcoming_birthdays(366) == [] and service.home()["coming"] == []
    assert changes(service, anna) == ["Changed: Birthday", "Contact added"]
    assert service.create({"first_name": "Ben", "birthday": known}, ACTOR)
    assert [k["birthday"] for k in service.contacts()] == [known, known]
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        assert json.loads(z.read("contacts.json"))["contacts"][0]["birthday"] == known


@pytest.mark.parametrize("known", PARTIAL)
def test_the_card_never_gets_a_partly_known_birthday(known):
    with pytest.raises(InvalidInput):
        apply(vcard(), {"birthday": known})


@pytest.mark.parametrize("wrong", ["80", "1980-13", "1980-5", "~1980-05", "1700", "about 1980", "~", "٢٠٠٠"])
def test_incomprehensible_birthday(service, anna, wrong):
    with pytest.raises(InvalidInput, match="Birthday: use YYYY-MM-DD"):
        service.update(anna, {"birthday": wrong}, None, ACTOR)


def test_a_whole_birthday_from_a_device_counts_and_the_year_is_kept_behind_it(service, pc):
    pc.put("a1.vcf", vcard(), new=True)
    service.update("a1", {"birthday": "~1980"}, None, ACTOR)
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1981-05-06"), etag=pc.etag("a1.vcf"))
    assert service.contact("a1")["birthday"] == "1981-05-06" and len(pc.events()) == 1
    # The same value again is no change and leaves everything alone.
    before = len(service.history())
    service.update("a1", {"birthday": "1981-05-06"}, None, ACTOR)
    assert len(service.history()) == before
    pc.put("a1.vcf", vcard(), etag=pc.etag("a1.vcf"))
    assert service.contact("a1")["birthday"] == "~1980"


def test_the_latest_birthday_entered_in_the_app_replaces_the_other_kind(service, pc, anna):
    service.update(anna, {"birthday": "1980"}, None, ACTOR)
    service.update(anna, {"birthday": "1981-05-06"}, None, ACTOR)
    assert service.contact(anna)["birthday"] == "1981-05-06" and len(pc.events()) == 1
    service.update(anna, {"birthday": "1980-05"}, None, ACTOR)
    assert service.contact(anna)["birthday"] == "1980-05" and pc.events() == {}
    service.update(anna, {"birthday": ""}, None, ACTOR)
    assert service.contact(anna)["birthday"] == ""
    service.restore(service.history(anna)[0]["id"], ACTOR)
    assert service.contact(anna)["birthday"] == "1980-05"


def test_clearing_also_clears_what_is_kept_behind_a_whole_birthday(service, pc):
    pc.put("a1.vcf", vcard(), new=True)
    service.update("a1", {"birthday": "1980"}, None, ACTOR)
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1981-05-06"), etag=pc.etag("a1.vcf"))
    assert service.update("a1", {"birthday": ""}, None, ACTOR)["birthday"] == ""


@pytest.mark.parametrize(
    "birthday, today, text",
    [
        ("1980-05-06", TODAY, "46 years old"),
        ("1980", TODAY, "about 46 years old"),
        ("~1980", TODAY, "about 46 years old"),
        ("1980-05", TODAY, "46 years old"),
        ("1980-12", TODAY, "about 46 years old"),
        ("1981-01", date(2026, 12, 31), "45 years old"),
        ("2025", TODAY, "about 1 year old"),
        ("2026", TODAY, ""),
        ("2190-05-06", TODAY, ""),
        ("--05-06", TODAY, ""),
        ("", TODAY, ""),
    ],
)
def test_age_is_only_as_certain_as_the_birthday(birthday, today, text):
    assert age(birthday, today) == text


def test_person_page(me, service, anna):
    shown = ("Born 1980 about 46", "Born May 1980", "Born around 1980 about 46", "Birthday 6 May 1980")
    for known, text in zip((*PARTIAL, "1980-05-06"), shown, strict=True):
        service.update(anna, {"birthday": known}, None, ACTOR)
        page = " ".join(visible(me.get(f"/contacts/{anna}").text))
        assert text.removesuffix(" about 46") in page and ("about" in page) == (" about 46" in text)


# --- The form ---


@pytest.mark.parametrize(
    "entered, stored",
    [
        (("", "", "1980", ""), "1980"),
        (("", "", "1980", "yes"), "~1980"),
        (("", "5", "1980", ""), "1980-05"),
        (("6", "5", "", ""), "--05-06"),
        (("6", "5", "1980", ""), "1980-05-06"),
        (("6", "5", "1980", "yes"), "1980-05-06"),  # the tick only counts for a year alone
        (("", "", "", "yes"), ""),
    ],
)
def test_every_sensible_combination_can_be_entered(me, service, anna, entered, stored):
    path = f"/contacts/{anna}/edit"
    values = dict(zip(("day", "month", "year", "estimated"), entered, strict=True))
    assert me.post(path, data=read_form(me.get(path).text) | values).status_code == 200
    assert service.contact(anna)["birthday"] == stored
    before = len(service.history())
    assert me.post(path, data=read_form(me.get(path).text)).status_code == 200
    assert len(service.history()) == before


@pytest.mark.parametrize(
    "entered, message",
    [
        (("6", "", ""), "Enter only the year, month and year, day and month, or all three."),
        (("6", "", "1980"), "Enter only the year, month and year, day and month, or all three."),
        (("", "5", ""), "Enter only the year, month and year, day and month, or all three."),
        (("x", "5", "1980"), "Enter only the year, month and year, day and month, or all three."),
        (("6", "13", "1980"), "Enter only the year, month and year, day and month, or all three."),
        (("31", "2", ""), "31 February doesn’t exist."),
        (("29", "2", "1981"), "29 February 1981 doesn’t exist."),
        (("", "", "80"), "The year of birth needs four digits"),
        (("", "", "1799"), "The year of birth needs four digits"),
        (("", "", "2500"), "The year of birth needs four digits"),
        (("", "", "2190"), "Birthday: 2190 is in the future."),
    ],
)
def test_what_the_form_says_about_a_wrong_birthday(me, service, anna, entered, message):
    path = f"/contacts/{anna}/edit"
    values = dict(zip(("day", "month", "year"), entered, strict=True)) | {"estimated": "yes"}
    if entered[2] == "2190":
        values.pop("estimated")
    response = me.post(path, data=read_form(me.get(path).text) | values)
    assert response.status_code == 400 and message in response.text
    again = read_form(response.text)
    assert (again["day"], again["month"], again["year"]) == (
        [entered[0]],
        [entered[1] if entered[1] != "13" else ""],
        [entered[2]],
    )
    assert ("estimated" in again) == ("estimated" in values)
    assert service.contact(anna)["birthday"] == ""


def test_the_tick_is_only_there_for_a_year_alone(browser, anna):  # noqa: F811
    browser.goto(f"/contacts/{anna}/edit")
    tick = browser.locator("[name=estimated]")
    browser.locator("[name=year]").fill("1980")
    expect(tick).to_be_visible()
    browser.locator("[name=month]").select_option("5")
    expect(tick).to_be_hidden()


# --- What can't be ---


@pytest.mark.parametrize(
    "fields, message",
    [
        ({"birthday": "2026-12-21"}, "Birthday: 21 December 2026 is in the future."),
        ({"birthday": "2027-01"}, "Birthday: January 2027 is in the future."),
        ({"birthday": "2190"}, "Birthday: 2190 is in the future."),
        ({"birthday": "~2030"}, "Birthday: around 2030 is in the future."),
        ({"death_date": "2027"}, "Date of death: 2027 is in the future."),
        ({"met_on": "1.1.2027"}, "Met on: 1 January 2027 is in the future."),
        ({"birthday": "1980", "death_date": "1979"}, "Date of death: 1979 is before the birth (1980)."),
        (
            {"birthday": "1980-05-06", "met_on": "5.5.1980"},
            "Met on: 5 May 1980 is before the birth (6 May 1980).",
        ),
        (
            {"birthday": "1980-05", "met_on": "1.4.1980"},
            "Met on: 1 April 1980 is before the birth (May 1980).",
        ),
        ({"birthday": "~1980", "met_on": "1965"}, "Met on: 1965 is before the birth (around 1980)."),
    ],
)
def test_impossible_dates_are_refused(service, anna, fields, message):
    for save in (
        lambda: service.update(anna, fields, None, ACTOR, today=TODAY),
        lambda: service.create({"first_name": "Ben", **fields}, ACTOR, today=TODAY),
    ):
        with pytest.raises(InvalidInput) as error:
            save()
        assert str(error.value) == message
    assert len(service.contacts()) == 1 and len(service.history()) == 1


@pytest.mark.parametrize(
    "fields",
    [
        {"birthday": "2026-12-20", "met_on": "2026-12-20", "death_date": "2026-12-20"},
        {"birthday": "2026", "met_on": "2026-12"},
        {"birthday": "1850-05-06", "death_date": "1900"},
        {"birthday": "1980-03", "met_on": "1980"},
        {"birthday": "1980", "death_date": "1980-03"},
        {"birthday": "--05-06", "met_on": "1900"},
        {"birthday": "~1980", "met_on": "1975"},  # an estimate can be off
    ],
)
def test_possible_dates_are_accepted(service, anna, fields):
    k = service.update(anna, fields, None, ACTOR, today=TODAY)
    assert {f: k[f] for f in fields} == fields


def test_plans_may_be_in_the_future(service, anna):
    for kind, details in (("moment", {}), ("note", {"text": "x"}), ("event", {"title": "x"})):
        service.set_entry(anna, kind, {**details, "date": "2190"}, ACTOR)
        assert service.contact(anna)["entries"][kind][0]["date"] == "2190"


def test_a_contradiction_is_also_found_against_what_is_stored(service, anna):
    service.update(anna, {"met_on": "1990"}, None, ACTOR)
    with pytest.raises(InvalidInput, match="Met on: 1990 is before the birth"):
        service.update(anna, {"birthday": "1995"}, None, ACTOR)


def test_what_a_device_sends_is_never_refused_and_stays_editable(me, service, pc):
    service.store.set_extras("a1", {**NO_EXTRAS, "met_on": "1970"}, ACTOR)
    assert pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:2190-05-06"), new=True).status_code == 201
    assert pc.contacts() and len(pc.events()) == 1
    assert me.get("/contacts/a1").status_code == 200
    path = "/contacts/a1/edit"
    assert me.post(path, data=read_form(me.get(path).text) | {"job": "Carpenter"}).status_code == 200
    k = service.update("a1", {"birthday": "2190-05-06", "met_on": "1970", "note": "x"}, None, ACTOR)
    assert (k["job"], k["note"], k["birthday"]) == ("Carpenter", "x", "2190-05-06")
    with pytest.raises(InvalidInput):
        service.update("a1", {"birthday": "2191-05-06"}, None, ACTOR)
    service.update("a1", {"birthday": "1960-05-06"}, None, ACTOR)
    service.restore(service.history("a1")[0]["id"], ACTOR)  # restoring is never refused either
    assert service.contact("a1")["birthday"] == "2190-05-06"
    assert field(pc.get(ADDRESS_BOOK + "a1.vcf").text, "BDAY") == "2190-05-06"


def test_old_history_without_the_field_can_still_be_restored(service, store, anna):
    service.update(anna, {"birthday": "1980"}, None, ACTOR)
    store.record(ACTOR, "extras", anna, '{"how_met": "Choir"}', "{}")
    service.restore(service.history(anna)[0]["id"], ACTOR)
    k = service.contact(anna)
    assert (k["how_met"], k["birthday"]) == ("Choir", "")


def test_over_mcp(server, key, service):  # noqa: F811
    e = call_tools(
        server,
        key,
        ("create_contact", {"fields": {"first_name": "Anna", "birthday": "~1980"}}),
        lambda e: ("get_contact", {"uid": e[0]["uid"]}),
        ("create_contact", {"fields": {"first_name": "Ben", "birthday": "2190-01-01"}}),
        ("create_contact", {"fields": {"first_name": "Ben", "birthday": "1980", "death_date": "1970"}}),
    )
    assert e[1]["birthday"] == "~1980" and "born" not in e[1]
    assert "is in the future" in e[2] and "before the birth" in e[3] and len(service.contacts()) == 1


def test_the_message_is_in_sight_even_after_coming_from_the_birthday_on_the_page(server, anna):
    with sync_playwright() as p:
        page = p.chromium.launch().new_page(base_url=server)  # not `browser`, the 400 is meant to happen
        page.goto("/login")
        page.goto(f"/contacts/{anna}/edit#birthday")
        page.locator("[name=year]").fill("2190")
        page.locator(".form-header [type=submit]").click()
        expect(page.get_by_role("alert")).to_be_in_viewport()
