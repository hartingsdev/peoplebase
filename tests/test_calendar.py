"""The calendar page: who has a birthday in a month."""

import pytest
from helpers import app_today
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

ACTOR = "Test"


def add(v, first_name, birthday, **more):
    return v.create({"first_name": first_name, "birthday": birthday, **more}, ACTOR)


def days(v, year, month, **options):
    return [(g["date"][8:], g["name"], g["turns"]) for g in v.birthdays_in(year, month, **options)]


def test_a_month_in_order_of_days_with_the_age_of_that_year(service):
    add(service, "Ben", "1990-05-20")
    add(service, "Cem", "--05-03")
    add(service, "Anna", "2000-05-20")
    add(service, "Dora", "1990-06-01")
    assert days(service, 2030, 5) == [("03", "Cem", None), ("20", "Anna", 30), ("20", "Ben", 40)]


def test_who_is_born_on_29_february_has_it_on_the_28th_in_other_years(service):
    add(service, "Anna", "1996-02-29")
    assert days(service, 2027, 2) == [("28", "Anna", 31)]
    assert days(service, 2028, 2) == [("29", "Anna", 32)]


def test_without_a_day_or_before_the_birth_nobody_is_listed(service):
    for birthday in ("1990", "1990-05", "~1990"):
        add(service, "Vague", birthday)
    add(service, "Ben", "2020-05-06")
    assert days(service, 2019, 5) == []
    assert days(service, 2020, 5) == [("06", "Ben", None)]  # the day of the birth


def test_the_deceased_only_on_request_and_without_an_age(service):
    add(service, "Anna", "1950-05-06", deceased=True)
    assert days(service, 2030, 5) == []
    assert days(service, 2030, 5, with_deceased=True) == [("06", "Anna", None)]


def test_the_page_shows_a_month_and_leads_to_the_ones_around_it(me, service):
    uid = add(service, "Anna", "1990-12-24")
    add(service, "Ida", "1950-12-02", deceased=True)
    page = me.get("/calendar", params={"month": "2030-12"}).text
    assert "December 2030" in page and f'href="/contacts/{uid}"' in page and "turns 40" in page
    assert 'href="/calendar?month=2030-11"' in page and 'href="/calendar?month=2031-01"' in page
    assert 'href="/calendar"' in page and "Ida" not in page
    both = me.get("/calendar", params={"month": "2030-12", "deceased": "1"}).text
    assert "Ida" in both and 'href="/calendar?month=2030-11&amp;deceased=1"' in both
    assert 'href="/calendar"' in me.get("/").text


def test_a_whole_year_in_order_of_days(service):
    add(service, "Ben", "1990-12-24")
    add(service, "Anna", "2000-01-05")
    add(service, "Cem", "--06-30")
    year = service.birthdays_in(2030, with_deceased=False)
    assert [(g["date"], g["name"]) for g in year] == [
        ("2030-01-05", "Anna"),
        ("2030-06-30", "Cem"),
        ("2030-12-24", "Ben"),
    ]


def test_the_year_shows_twelve_months_with_the_days_that_have_somebody(me, service):
    uid = add(service, "Anna", "1990-12-24")
    add(service, "Ben", "1990-03-01")
    page = me.get("/calendar", params={"view": "year", "month": "2030-12"}).text
    assert page.count('class="mini"') == 12 and "2030" in page
    assert page.count('class="has') == 2
    assert 'href="/calendar?view=year&amp;month=2030-12&amp;day=2030-12-24#day"' in page
    # A month leads into its page, and the toggle back keeps the month
    assert 'href="/calendar?month=2030-03"' in page and 'href="/calendar?month=2030-12"' in page
    assert 'href="/calendar?view=year&amp;month=2029-12"' in page and "2031-12" in page
    assert uid not in page  # the names come only after a day was chosen


def test_choosing_a_day_in_the_year_names_who_has_a_birthday(me, service):
    uid = add(service, "Anna", "1990-12-24")
    add(service, "Ben", "1990-03-01")
    page = me.get("/calendar", params={"view": "year", "month": "2030-12", "day": "2030-12-24"}).text
    day = page.split('id="day"')[1]
    assert f'href="/contacts/{uid}"' in day and "Ben" not in day and "turns 40" in day
    assert 'aria-current="date"' not in day.split("</section>")[0]
    for wrong in ("2030-12-25", "2029-12-24", "x", "2030-02-30"):  # nobody, another year, nonsense
        other = me.get("/calendar", params={"view": "year", "month": "2030-12", "day": wrong}).text
        assert 'id="day"' not in other, wrong


def test_the_year_follows_the_deceased_toggle_and_the_month_the_year_the_toggle(me, service):
    add(service, "Ida", "1950-05-06", deceased=True)
    year = me.get("/calendar", params={"view": "year", "month": "2030-05", "deceased": "1"}).text
    assert 'class="has' in year and "deceased=1" in year
    assert 'class="has' not in me.get("/calendar", params={"view": "year", "month": "2030-05"}).text
    month = me.get("/calendar", params={"month": "2030-05"}).text
    assert 'href="/calendar?view=year&amp;month=2030-05"' in month


@pytest.mark.parametrize("month", ["", "x", "2030-13", "2030", "0000-01", "9999-12", "2030-1-1"])
def test_a_month_that_makes_no_sense_shows_the_current_one(me, month):
    response = me.get("/calendar", params={"month": month})
    today = app_today()
    assert response.status_code == 200 and f'datetime="{today:%Y-%m}-01"' in response.text


@pytest.mark.parametrize("width, columns", [(1280, True), (390, False)])
def test_a_grid_on_a_computer_and_a_list_on_a_phone(browser, service, width, columns):  # noqa: F811
    add(service, "Anna", "1990-12-24")
    browser.set_viewport_size({"width": width, "height": 850})
    browser.goto("/calendar?month=2030-12")
    expect(browser.locator(".month > li:visible")).to_have_count(31 if columns else 1)
    browser.locator(".month a", has_text="Anna").click()
    browser.wait_for_url("**/contacts/*")
