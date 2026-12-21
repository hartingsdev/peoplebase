"""The start page: the weeks around today, what was lately, what is coming, and this day in other years."""

from datetime import date, timedelta

import pytest
from helpers import app_today
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase.vcard import InvalidInput

ACTOR = "Test"
TODAY = date(2026, 12, 20)


@pytest.fixture
def people(service):
    return {n: service.create({"first_name": n}, ACTOR) for n in ("Anna", "Ben", "Cem", "Dora")}


def moment(service, names, day, title="Barbecue", people=None, **details):
    first, *others = [people[n] for n in names]
    service.set_entry(first, "moment", {"title": title, "date": day, "people": others, **details}, ACTOR)


def test_every_moment_once_newest_first_and_nothing_from_the_future(service, people):
    moment(service, ["Anna", "Cem"], "2026-12-01", "Old", people)
    moment(service, ["Ben", "Anna"], "2026-12-19", "New", people)
    moment(service, ["Ben"], "2026-12-24", "Planned", people)
    moment(service, ["Ben"], "2026", "Sometime", people)
    home = service.home(TODAY)
    assert [m["title"] for m in home["lately"]] == ["New", "Old", "Sometime"]
    assert [p["name"] for p in home["lately"][0]["people"]] == ["Anna", "Ben"]


def test_this_day_in_other_years(service, people):
    moment(service, ["Anna"], "2025-12-20", "Last year", people)
    moment(service, ["Anna"], "2023-12-20", "Long ago", people)
    moment(service, ["Anna"], "2025-12", "Some day in December", people)
    moment(service, ["Anna"], "2026-12-20", "Today", people)
    assert [(m["title"], m["years"]) for m in service.home(TODAY)["look_back"]] == [
        ("Last year", 1),
        ("Long ago", 3),
    ]


def test_what_is_coming(service, people):
    service.update(people["Anna"], {"birthday": "1990-12-22"}, None, ACTOR)
    service.update(people["Ben"], {"birthday": "--12-28"}, None, ACTOR)
    service.update(people["Cem"], {"met_on": "2016-12-25", "birthday": "1990-06-01"}, None, ACTOR)
    service.update(people["Dora"], {"met_on": "2023-12-26"}, None, ACTOR)  # three years is no anniversary
    coming = service.home(TODAY)["coming"]
    assert [(c["kind"], c["person"]["name"], c["years"], c["in_days"]) for c in coming] == [
        ("birthday", "Anna", 36, 2),
        ("met", "Cem", 10, 5),
        ("birthday", "Ben", None, 8),
    ]
    service.update(people["Cem"], {"deceased": True}, None, ACTOR)
    assert "Cem" not in [c["person"]["name"] for c in service.home(TODAY)["coming"]]


def test_the_next_birthday_is_shown_even_if_it_is_far_away(service, people):
    service.update(people["Anna"], {"birthday": "1990-06-01"}, None, ACTOR)
    assert [c["person"]["name"] for c in service.home(TODAY)["coming"]] == ["Anna"]


def test_who_has_not_been_around_for_a_while(service, people):
    moment(service, ["Anna"], "2026-08-01", "Lake", people)
    moment(service, ["Ben"], "2025-03", "Games", people)
    moment(service, ["Cem"], "2026-12-01", "Coffee", people)
    moment(service, ["Cem"], "2026-01-01", "New Year", people)
    quiet = service.home(TODAY)["quiet"]
    # Dora never had a moment, so nothing is known about her.
    assert [(q["person"]["name"], q["last"]["title"]) for q in quiet] == [("Anna", "Lake"), ("Ben", "Games")]


def test_i_am_not_one_of_my_people(service, people):
    service.set_me(people["Anna"])
    service.update(people["Anna"], {"birthday": "1990-12-22"}, None, ACTOR)
    moment(service, ["Anna", "Ben"], "2026-12-19", "Coffee", people)
    home = service.home(TODAY)
    assert [p["name"] for p in home["lately"][0]["people"]] == ["Ben"] and home["coming"] == []


# --- The page ---


def test_a_moment_from_the_start_page(me, service, people):
    ids = [people["Ben"], people["Cem"]]
    response = me.post("/moments", data={"kind": "moment", "value": "call", "title": "", "people": ids})
    assert response.url.path == "/" and "Called" in response.text
    (m,) = service.contact(people["Cem"])["entries"]["moment"]
    assert m["with"] == ["Ben"] and m["value"] == "call"


def test_without_people_nothing_is_lost(me, service, people):
    data = {"kind": "moment", "value": "other", "title": "Walk", "date": "soon", "people": [people["Ben"]]}
    response = me.post("/moments", data=data)
    assert response.status_code == 400 and 'value="Walk"' in response.text and 'value="soon"' in response.text
    assert f'value="{people["Ben"]}" checked' in response.text
    response = me.post("/moments", data={"kind": "moment", "title": "Walk"})
    assert response.status_code == 400 and "Choose who was there." in response.text
    assert service.home()["lately"] == []


def test_the_page_does_not_list_everybody(me, service, people):
    page = me.get("/").text.split("<main")[1]
    cards = page.split('class="compose')[1].split("</details>")[1] if 'class="compose' in page else page
    assert "Dora" not in cards.split("New in your contacts")[0]
    assert "Nothing written down yet" in page


def test_empty_and_first_steps(me, service):
    assert "Add your first contact" in me.get("/").text
    service.create({"first_name": "Anna", "birthday": "1990-06-01", "how_met": "Choir"}, ACTOR)
    page = me.get("/").text
    assert "Nothing written down yet" in page and "Anna turns" in page


def day(offset):
    return (app_today() + timedelta(days=offset)).isoformat()


def test_the_band_of_days_and_writing_for_a_past_day(browser, service, people):  # noqa: F811
    moment(service, ["Anna", "Ben"], day(-2), "Coffee", people)
    moment(service, ["Cem"], day(-5), "Tea", people)
    moment(service, ["Dora"], day(0), "Walk", people)
    coming = app_today() + timedelta(days=3)
    service.update(
        people["Dora"], {"birthday": f"1980-{coming:%m-%d}" if coming.day != 29 else "--03-01"}, None, ACTOR
    )
    browser.goto("/")
    faces = browser.locator(f'.band .slot[data-day="{day(-2)}"] a[data-person]')
    expect(faces).to_have_count(2)
    faces.first.hover()
    expect(browser.locator(".rowlist .lit")).to_contain_text("Coffee")
    faces.first.click()
    expect(browser.locator("#sheet h1")).to_have_text("Anna")
    browser.locator("#sheet .close").click()
    browser.locator(f'.band .slot[data-day="{day(-5)}"] .fill').click(position={"x": 5, "y": 5})
    form = browser.locator("#write dialog form")
    expect(form).to_be_visible()
    assert form.locator("[name=date]").input_value() != ""
    form.get_by_label("Title").fill("Phone call")
    form.locator(".people-picker [type=search]").click()
    form.locator(".people-picker label", has_text="Ben").click()
    browser.keyboard.press("Escape")
    form.get_by_role("button", name="Add").click()
    expect(browser.locator(".rowlist", has_text="Phone call")).to_be_visible()
    assert service.contact(people["Ben"])["entries"]["moment"][1]["date"] == day(-5)


def test_searching_from_anywhere_on_the_page(browser, service, people):  # noqa: F811
    browser.goto("/")
    expect(browser.locator("#results")).to_be_hidden()
    browser.keyboard.press("/")
    browser.keyboard.type("dor")
    expect(browser.locator("#results a")).to_have_count(1)
    browser.keyboard.press("Enter")
    expect(browser.locator("#sheet h1")).to_have_text("Dora")
    browser.keyboard.press("Escape")
    browser.locator(".finder input").fill("ann")
    expect(browser.locator("#results a")).to_have_count(1)
    browser.keyboard.press("Escape")
    expect(browser.locator("#results")).to_be_hidden()


@pytest.mark.parametrize("width", [390, 760, 1000, 1440])
def test_the_band_fits_every_width(browser, service, people, width):  # noqa: F811
    moment(service, ["Anna", "Ben", "Cem", "Dora"], day(-1), "Games", people)
    browser.set_viewport_size({"width": width, "height": 900})
    browser.goto("/")
    slots = browser.locator(".band .slot:visible")
    assert slots.count() % 2 == 1 and slots.count() >= 7
    middle = slots.nth(slots.count() // 2)
    expect(middle).to_contain_text("Today")
    assert slots.first.bounding_box()["width"] >= 26
    assert browser.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_ai_gets_the_same_overview(service, people):
    with pytest.raises(InvalidInput):
        service.add_moment([], {}, ACTOR)
    service.add_moment([people["Ben"], people["Anna"]], {"title": "Tea"}, ACTOR)
    assert service.home()["lately"][0]["title"] == "Tea"


# --- The band is always there, writing opens a window, only a few people are suggested ---


def test_the_band_is_there_from_the_first_contact(me, service):
    uid = service.create({"first_name": "Anna", "how_met": "Choir"}, ACTOR)
    assert 'class="band' in me.get("/").text
    service.set_me(uid)  # nobody to write something down with
    assert 'class="band' not in me.get("/").text


def is_window(page, selector):
    return page.locator(selector).evaluate("e => e.matches(':modal')")


def test_writing_opens_a_window_on_the_start_page(browser, service, people):  # noqa: F811
    browser.goto("/")
    before = browser.locator(".band").bounding_box()
    browser.locator("#write > summary").click()
    window = browser.locator("#write dialog")
    expect(window).to_be_visible()
    assert is_window(browser, "#write dialog")
    expect(window.get_by_label("Title")).to_be_focused()
    assert browser.locator(".band").bounding_box() == before  # nothing moves behind it
    window.get_by_label("Title").fill("Tea")
    browser.keyboard.press("Escape")
    expect(window).to_be_hidden()
    # What was typed is still there.
    browser.locator("#write > summary").click()
    expect(window.get_by_label("Title")).to_have_value("Tea")
    window.get_by_role("button", name="Close").click()
    expect(window).to_be_hidden()


def test_an_error_comes_back_in_the_window(browser, service, people):  # noqa: F811
    browser.allowed_errors = ("400",)
    browser.goto("/")
    browser.locator("#write > summary").click()
    window = browser.locator("#write dialog")
    window.get_by_label("Title").fill("Tea")
    window.get_by_role("button", name="Add").click()
    expect(window.locator(".warning")).to_have_text("Choose who was there.")
    assert is_window(browser, "#write dialog")
    expect(window.get_by_label("Title")).to_have_value("Tea")


def test_writing_opens_a_window_on_the_page_of_a_person_too(browser, service, people):  # noqa: F811
    browser.goto("/")
    browser.keyboard.press("/")
    browser.keyboard.type("anna")
    browser.keyboard.press("Enter")
    sheet = browser.locator("#sheet")
    sheet.locator(".moments > details > summary").first.click()
    window = sheet.locator(".moments dialog")
    expect(window).to_be_visible()
    window.get_by_label("Title").fill("Tea")
    window.get_by_role("button", name="Add").click()
    expect(sheet.locator(".moments .entry-row")).to_contain_text("Tea")
    expect(sheet.locator(".moments dialog")).to_be_hidden()


def test_choosing_people_is_a_multiselect_with_a_filter(browser, service, people):  # noqa: F811
    for n in range(10):
        service.create({"first_name": f"Zed{n}"}, ACTOR)
    browser.goto("/")
    browser.locator("#write > summary").click()
    picker = browser.locator("#write .people-picker")
    search, options, chosen = (
        picker.locator(s) for s in ("[type=search]", ".people label:visible", ".chosen button")
    )
    expect(options).to_have_count(0)
    search.click()
    expect(options).to_have_count(14)
    assert options.all_inner_texts()[:4] == ["Anna", "Ben", "Cem", "Dora"]
    search.fill("be")
    expect(options).to_have_text(["Ben"])
    options.click()
    expect(chosen).to_have_text(["Ben"])
    # It stays open and the field is ready for the next one.
    expect(search).to_have_value("")
    expect(search).to_be_focused()
    expect(options).to_have_count(14)
    # By keyboard: Enter takes the marked one, the arrow keys mark another.
    browser.keyboard.type("zed")
    browser.keyboard.press("ArrowDown")
    browser.keyboard.press("Enter")
    expect(chosen).to_have_text(["Ben", "Zed1"])
    browser.keyboard.press("Backspace")
    expect(chosen).to_have_text(["Ben"])
    # Escape closes the list first, not the window.
    browser.keyboard.press("Escape")
    expect(options).to_have_count(0)
    expect(browser.locator("#write dialog")).to_be_visible()
    chosen.click()
    expect(chosen).to_have_count(0)
    search.click()
    browser.locator("#write").get_by_label("Title").click()
    expect(options).to_have_count(0)
    search.click()
    options.nth(2).click()
    browser.keyboard.press("Escape")
    browser.locator("#write dialog").get_by_role("button", name="Add", exact=True).click()
    expect(browser.locator(".rowlist p").first).to_contain_text("Cem")


@pytest.mark.parametrize("width, height", [(1440, 900), (1440, 560), (390, 844)])
def test_the_list_lies_over_the_window_without_changing_it(browser, service, people, width, height):  # noqa: F811
    for n in range(30):
        service.create({"first_name": f"Zed{n:02}"}, ACTOR)
    browser.set_viewport_size({"width": width, "height": height})
    browser.goto("/")
    browser.locator("#write > summary").click()
    window, picker = browser.locator("#write dialog"), browser.locator("#write .people-picker")
    field, options = picker.locator(".picker-field"), picker.locator(".people")
    field.scroll_into_view_if_needed()
    size = "e => [e.offsetHeight, e.scrollHeight]"
    before = window.evaluate(size)
    picker.locator("[type=search]").click()
    expect(options).to_be_visible()
    assert window.evaluate(size) == before
    box, at = options.bounding_box(), field.bounding_box()
    # Completely on the screen, and directly below the field, or above it if there is no room.
    assert box["y"] >= 0 and box["y"] + box["height"] <= height and box["height"] >= 120
    assert abs(box["x"] - at["x"]) < 2 and abs(box["width"] - at["width"]) < 2
    gaps = box["y"] - at["y"] - at["height"], at["y"] - box["y"] - box["height"]
    assert any(0 <= gap < 12 for gap in gaps)
    last = picker.locator(".people label").last
    last.scroll_into_view_if_needed()
    last.click()
    expect(picker.locator(".chosen button")).to_have_text(["Zed29"])
    picker.locator("[type=search]").click()
    window.get_by_role("button", name="Close").click()
    expect(options).to_be_hidden()
    browser.locator("#write > summary").click()
    expect(window).to_be_visible()
    expect(options).to_be_hidden()
