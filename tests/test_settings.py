"""Settings: access for devices and agents, how long it is valid, and the menu that folds."""

import base64
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from helpers import Device, app_today
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase.store import Store


def expire(store, days):
    """Moves the end of every access to `days` from now."""
    end = (datetime.now(UTC) + timedelta(days=days)).isoformat(timespec="seconds")
    with store.db() as db:
        db.execute("UPDATE access_key SET expires = ?", (end,))


def test_access_without_an_end_stays_valid(store):
    secret = store.create_key("Phone", "dav")
    (key,) = store.list_keys()
    assert (key["expires"], key["valid_days"]) == (None, None)
    assert store.check_key(secret, "dav")["name"] == "Phone"


def test_expired_access_is_refused_everywhere_but_stays_in_the_list(store, dav, server):
    import httpx

    password, key = store.create_key("Phone", "dav", 30), store.create_key("Script", "api", 30)
    assert Device(dav, password).propfind("/me/").status_code == 207
    expire(store, -1)
    assert Device(dav, password).propfind("/me/").status_code == 401
    headers = {"Authorization": f"Bearer {key}"}
    assert httpx.get(f"{server}/export", headers=headers).status_code == 303
    assert [k["name"] for k in store.list_keys()] == ["Phone", "Script"]


def test_renewing_replaces_the_secret_and_starts_the_time_again(store):
    old = store.create_key("Phone", "dav", 30)
    expire(store, -1)
    (before,) = store.list_keys()
    renewed = store.renew_key(before["id"], 90)
    (after,) = store.list_keys()
    assert (renewed["name"], renewed["kind"], after["id"]) == ("Phone", "dav", before["id"])
    assert store.check_key(old, "dav") is None and store.check_key(renewed["secret"], "dav")
    assert after["valid_days"] == 90
    assert 89 <= (datetime.fromisoformat(after["expires"]) - datetime.now(UTC)).days <= 90


def test_revoked_access_cannot_be_renewed(store):
    store.create_key("Phone", "dav")
    number = store.list_keys()[0]["id"]
    store.revoke_key(number)
    assert store.renew_key(number, None) is None and store.renew_key(999, None) is None


def test_a_database_from_before_still_works(store):
    secret = store.create_key("Phone", "dav")
    with sqlite3.connect(store.file) as db:
        db.execute("ALTER TABLE access_key DROP COLUMN expires")
        db.execute("ALTER TABLE access_key DROP COLUMN valid_days")
        db.execute("PRAGMA user_version = 0")
    assert Store(store.file.parent).check_key(secret, "dav")


# --- The page ---


def test_creating_and_renewing_on_the_page(me, store):
    page = me.post("/settings", data={"name": "Phone", "kind": "dav", "valid_days": "90"}).text
    assert "Phone is ready" in page and "Valid until" in page
    number = store.list_keys()[0]["id"]
    page = me.post(f"/settings/access/{number}/renew", data={"valid_days": ""}).text
    secret = page.split("<code>")[3].split("</code>")[0]
    assert store.check_key(secret, "dav") and store.list_keys()[0]["expires"] is None
    assert secret not in me.get("/settings").text
    assert me.post("/settings/access/999/renew", data={"valid_days": ""}).status_code == 404


def in_days(days):
    return (app_today() + timedelta(days=days)).isoformat()


@pytest.mark.parametrize(
    "details",
    [{"valid_days": d} for d in ("-1", "0", "x", "31")]
    + [
        {"valid_days": "until", "valid_until": d}
        for d in ("", "soon", in_days(-1), in_days(0), in_days(4000))
    ],
)
def test_impossible_periods_are_refused(me, store, details):
    assert me.post("/settings", data={"name": "a", "kind": "dav"} | details).status_code == 400
    assert store.list_keys() == []


def test_access_until_a_chosen_day(me, store):
    day = in_days(17)
    me.post("/settings", data={"name": "a", "kind": "dav", "valid_days": "until", "valid_until": day})
    (key,) = store.list_keys()
    assert key["valid_days"] == 17
    page = me.get("/settings").text
    assert f'value="{day}"' in page.split("/renew")[1]  # renewing offers the same period again


def test_access_ends_with_the_day_not_in_the_middle_of_it(store):
    store.create_key("a", "dav", 30)
    end = datetime.fromisoformat(store.list_keys()[0]["expires"]).astimezone(ZoneInfo("Europe/Berlin"))
    assert (end.hour, end.minute) == (23, 59)


@pytest.mark.parametrize("may, kind", [("read", "api-read"), ("edit", "api")])
def test_one_choice_for_agents_with_or_without_editing(browser, store, may, kind):  # noqa: F811
    browser.goto("/settings")
    browser.get_by_label("Name").fill("Agent")
    options = browser.locator(".options input[name=may]")
    expect(options.first).to_be_hidden()
    browser.locator(".options label", has_text="Agent or script").click()
    expect(browser.locator(".options input[value=read]")).to_be_checked()
    browser.locator(f".options input[value={may}]").check()
    until = browser.locator(".add-access input[type=date]")
    expect(until).to_be_hidden()
    browser.get_by_label("Valid for").select_option("until")
    until.fill(in_days(5))
    browser.get_by_role("button", name="Create access").click()
    expect(browser.locator(".key h3")).to_have_text("Agent is ready")
    assert [(k["kind"], k["valid_days"]) for k in store.list_keys()] == [(kind, 5)]


def test_the_page_warns_in_time(me, store):
    store.create_key("Phone", "dav", 30)
    assert "expiring soon" not in me.get("/").text
    expire(store, 5)
    assert "expires in 5 days" in me.get("/settings").text.lower()
    assert '<b class="new" title="Expired or expiring soon">1</b>' in me.get("/").text
    expire(store, -2)
    assert "Expired on" in me.get("/settings").text


def test_old_names_are_gone(me):
    page = me.get("/settings").text
    assert "eM Client" not in page and "Devices and AI" not in page
    assert me.get("/devices").status_code == 404


# --- The menu ---


@pytest.mark.parametrize("width, at_first", [(1440, True), (1000, False)])
def test_menu_folds_and_remembers_it_for_this_width(browser, width, at_first):  # noqa: F811
    browser.set_viewport_size({"width": width, "height": 800})
    browser.goto("/")
    button, circles = browser.locator("#menu-toggle"), browser.locator(".sidebar .brand")
    expect(button).to_have_attribute("aria-expanded", str(at_first).lower())
    expect(circles).to_be_visible(visible=at_first)
    button.click()
    expect(circles).to_be_visible(visible=not at_first)
    browser.goto("/people")
    expect(circles).to_be_visible(visible=not at_first)
    expect(button).to_have_attribute("aria-expanded", str(not at_first).lower())
    # The other width keeps its own state.
    browser.set_viewport_size({"width": 2440 - width, "height": 800})
    expect(circles).to_be_visible(visible=not at_first)
    browser.set_viewport_size({"width": 390, "height": 800})
    expect(button).to_be_hidden()


def test_nothing_jumps_when_the_menu_folds(browser, service):  # noqa: F811
    service.create({"first_name": "Anna", "circles": ["Choir"]}, "Test")
    browser.goto("/settings")
    positions = """() => [...document.querySelectorAll('#menu-toggle svg, .sidebar .nav-item > :first-child')]
        .map(e => { const b = e.getBoundingClientRect(); return [b.x, b.y, b.width].map(Math.round); })"""
    before = browser.evaluate(positions)
    assert len(before) > 8
    browser.locator("#menu-toggle").click()
    expect(browser.locator(".sidebar")).to_have_css("width", "60px")
    assert browser.evaluate(positions) == before
    assert browser.locator(".sidebar .nav-item").first.get_attribute("title") == "Home"
    expect(browser.get_by_role("link", name="Settings")).to_be_visible()


def test_network_uses_the_space_of_the_folded_menu(browser, service):  # noqa: F811
    a, b = (service.create({"first_name": n}, "Test") for n in ("Anna", "Ben"))
    service.set_relationship(a, "friend", b, "Test")
    browser.goto("/network")
    browser.locator("#stage.ready:not([data-moving])").wait_for()
    browser.locator("#menu-toggle").click()
    browser.locator("#stage.ready:not([data-moving])").wait_for()
    boxes = [e.bounding_box() for e in browser.locator("#network .node:not(.gone) .disc").all()]
    stage = browser.locator("#stage").bounding_box()
    center = sum(b["x"] + b["width"] / 2 for b in boxes) / len(boxes)
    assert abs(center - (stage["x"] + stage["width"] / 2)) < 30


@pytest.mark.parametrize("width", [360, 390])
def test_every_label_fits_into_the_small_menu(browser, service, width):  # noqa: F811
    service.set_language("de")  # the longer words
    browser.set_viewport_size({"width": width, "height": 800})
    browser.goto("/settings")
    items = browser.locator(".sidebar .nav-item:visible")
    assert items.count() == 6
    cut = items.locator("span").evaluate_all(
        "es => es.filter(e => e.scrollWidth > e.clientWidth).map(e => e.innerText)"
    )
    assert cut == []
    box = browser.locator(".sidebar").bounding_box()
    assert min(box["width"], box["height"]) < 90


def test_circles_in_the_menu_can_be_folded(browser, service):  # noqa: F811
    service.create({"first_name": "Anna", "circles": ["Choir"]}, "Test")
    browser.goto("/")
    button = browser.get_by_role("button", name="Circles")
    choir, family = (browser.locator(".sidebar .nav-item", has_text=name) for name in ("Choir", "Family"))
    expect(button).to_have_attribute("aria-expanded", "true")
    expect(choir).to_be_visible()
    button.click()
    expect(button).to_have_attribute("aria-expanded", "false")
    expect(choir).to_be_hidden()
    browser.goto("/people?circle=Choir")
    # The one that is open stays in sight.
    expect(choir).to_be_visible()
    expect(family).to_be_hidden()
    browser.get_by_role("button", name="Circles").click()
    expect(family).to_be_visible()


# --- The secret is shown once ---


def test_a_new_secret_is_shown_exactly_once_after_a_redirect(me, guest, store):
    for path, data in (("/settings", {"name": "Phone", "kind": "dav"}), ("/settings/access/1/renew", {})):
        response = me.post(path, data=data, follow_redirects=False)
        assert (response.status_code, response.headers["location"]) == (303, "/settings#access-1")
        page = me.get("/settings").text
        secret = page.split("<code>")[3].split("</code>")[0]
        assert store.check_key(secret, "dav")
        cookie = me.cookies["peoplebase"].split(".")[0]
        sent = response.headers["set-cookie"].split("peoplebase=")[1].split(".")[0]
        for value in (cookie, sent):
            assert secret.encode() not in base64.b64decode(value + "==")
        assert "Phone is ready" not in me.get("/settings").text
        assert store.check_key(secret, "dav")  # looking again changed nothing


def test_reloading_after_renewing_keeps_the_new_secret(browser, store):  # noqa: F811
    store.create_key("Phone", "dav")
    browser.goto("/settings")
    browser.locator("summary", has_text="New password").click()
    browser.locator("form[action$=renew] button").click()
    secret = browser.locator(".key code").last.text_content()
    browser.reload()
    expect(browser.locator(".key")).to_have_count(0)
    assert store.check_key(secret, "dav")


def test_without_saying_what_it_may_do_a_key_only_reads(me, store):
    me.post("/settings", data={"name": "Agent", "kind": "api"})
    assert store.list_keys()[0]["kind"] == "api-read"


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("name", ["My very long phone name for testing the list", "A" * 60])
def test_long_names_fit_on_a_phone(browser, store, name):  # noqa: F811
    store.create_key(name, "dav", 30)
    browser.set_viewport_size({"width": 360, "height": 800})
    browser.goto("/settings")
    for number in (0, 1):
        browser.reload()  # a question hides the other buttons of its line until it is cancelled
        browser.locator(".rows summary").nth(number).click()
        assert browser.evaluate("document.documentElement.scrollWidth") == 360
        button = browser.locator(".rows details[open] .button")
        expect(button).to_be_visible()
        card, box = browser.locator(".card:has(.rows)").bounding_box(), button.bounding_box()
        assert box["x"] + box["width"] <= card["x"] + card["width"]


def test_the_version_is_at_the_bottom_but_not_public(me, guest):
    assert "Version 1.2.3" in me.get("/settings").text
    me.post("/logout")
    for address in ("/", "/healthz"):
        assert "1.2.3" not in guest.get(address, follow_redirects=False).text


def test_without_a_client_for_agents_the_page_offers_only_keys(me):
    page = me.get("/settings").text
    assert "Client ID" not in page and "isn’t set up here yet" in page
    assert "claude mcp add" in page and "no secret to copy" not in page


def test_a_new_key_is_ready_to_copy_for_every_agent(browser, server, store):  # noqa: F811
    browser.goto("/settings")
    agents = browser.locator("section[aria-labelledby=agents]")
    agents.locator("summary", has_text="Claude Code").click()
    expect(agents.locator("code", has_text="claude mcp add")).to_contain_text(
        f'peoplebase {server}/mcp --header "Authorization: Bearer YOUR_KEY"'
    )
    store.create_key("Bot", "api")
    browser.reload()
    row = browser.locator(".rows li", has_text="Bot")
    row.locator("summary", has_text="New key").click()
    row.get_by_role("button", name="Create new key").click()
    secret = row.locator(".key dd code").first.text_content()
    assert store.check_key(secret, "api")
    for agent, command in (
        ("Claude Code", "claude mcp add"),
        ("Codex", "codex mcp add"),
        ("Others", re.compile("^http")),
    ):
        row.locator("summary", has_text=agent).click()
        text = row.locator("pre code", has_text=command)
        expect(text).to_be_visible()
        expect(text).to_contain_text(secret)
    assert "YOUR_KEY" in agents.inner_html() and secret not in agents.inner_html()
    browser.reload()
    assert secret not in browser.content()


def test_a_device_gets_no_commands_for_agents(me):
    page = me.post("/settings", data={"name": "Phone", "kind": "dav"}).text
    assert page.count("claude mcp add") == 1  # only the one in the section about agents


def test_a_new_secret_appears_where_it_was_asked_for(browser, store):  # noqa: F811
    for name in ("Phone", "Tablet", "Laptop"):
        store.create_key(name, "dav")
    browser.goto("/settings")
    row = browser.locator(".rows li", has_text="Tablet")
    row.locator("summary", has_text="New password").click()
    row.get_by_role("button", name="Create new password").click()
    expect(row.locator(".key")).to_contain_text("Tablet is ready")
    expect(row.locator(".key")).to_be_in_viewport()
    browser.locator(".add-access > summary").click()
    browser.get_by_label("Name", exact=True).fill("Watch")
    browser.get_by_role("button", name="Create access").click()
    expect(browser.locator(".key")).to_have_count(1)
    expect(browser.locator(".rows li", has_text="Watch").locator(".key")).to_be_in_viewport()


def test_the_button_says_what_one_gets(me, store):
    store.create_key("Phone", "dav")
    store.create_key("Agent", "api")
    page = me.get("/settings").text
    assert "New password: Phone" in page and "New key: Agent" in page and "Renew" not in page


def test_a_new_password_comes_without_hints_for_single_apps(me):
    """The settings for DAVx5 and Google Calendar are in docs/operations.md, not on the page."""
    page = me.post("/settings", data={"name": "Phone", "kind": "dav"}).text
    assert "Groups are per-contact categories" not in page and "Manage accounts" not in page


@pytest.mark.parametrize("which", ["New password", "Revoke"])
def test_a_question_shows_only_cancel_and_confirm(browser, store, which):  # noqa: F811
    store.create_key("Phone", "dav")
    browser.goto("/settings")
    row = browser.locator(".rows li", has_text="Phone")
    row.locator("summary", has_text=which).click()
    buttons = row.locator("button:visible, a:visible, summary:visible")
    expect(buttons).to_have_text(
        ["Cancel", "Create new password" if which == "New password" else "Revoke Phone"]
    )
    row.get_by_role("link", name="Cancel").click()
    expect(row.locator("summary:visible")).to_have_text(["New password", "Revoke"])
    assert store.list_keys()[0]["name"] == "Phone"


def test_removing_a_circle_can_be_cancelled(browser, service):  # noqa: F811
    service.create({"first_name": "Anna", "circles": ["Choir"]}, "Test")
    browser.goto("/settings")
    row = browser.locator(".rows li", has_text="Choir")
    row.locator("summary", has_text="Remove").click()
    expect(row.locator("button:visible, a.secondary:visible, summary:visible")).to_have_text(
        ["Cancel", "Remove “Choir”"]
    )
    row.get_by_role("link", name="Cancel").click()
    expect(row.locator("summary:visible")).to_have_text(["Rename", "Remove"])


# --- Map service ---

ADDRESS = {
    "street": "Main Street 1\nBack house",
    "postal_code": "12345",
    "city": "Example Town",
    "country": "Germany",
}
MAPS = {
    "openstreetmap": "https://www.openstreetmap.org/search?query=",
    "google": "https://www.google.com/maps/search/?api=1&amp;query=",
    "apple": "https://maps.apple.com/?q=",
}
QUERY = "Main+Street+1+Back+house+12345+Example+Town+Germany"


def test_map_links_are_built_from_the_address():
    from peoplebase.web import map_link

    assert map_link(ADDRESS, "openstreetmap") == f"https://www.openstreetmap.org/search?query={QUERY}"
    assert map_link(ADDRESS, "google") == f"https://www.google.com/maps/search/?api=1&query={QUERY}"
    assert map_link({"city": "A&B", "street": ""}, "apple") == "https://maps.apple.com/?q=A%26B"


def test_the_map_service_is_asked_for_every_time_by_default(me, service, store):
    assert store.map_service == "ask"
    page = me.get(f"/contacts/{service.create({'first_name': 'Anna', 'addresses': [ADDRESS]}, 'Test')}").text
    # Without JavaScript a <details> opens and shows all three as plain links.
    menu = page[
        page.index('<details class="menu map">') : page.index("</details>", page.index('class="menu map"'))
    ]
    for start in MAPS.values():
        assert f'href="{start}{QUERY}" target="_blank" rel="noreferrer"' in menu
    assert ">OpenStreetMap<" in menu and ">Google Maps<" in menu and ">Apple Maps<" in menu


@pytest.mark.parametrize("choice", MAPS)
def test_a_chosen_map_service_is_linked_directly(me, service, store, choice):
    assert me.post("/settings/map", data={"map_service": choice}).url.path == "/settings"
    assert store.map_service == choice and Store(store.file.parent).map_service == choice
    assert f'value="{choice}" selected' in me.get("/settings").text
    page = me.get(f"/contacts/{service.create({'first_name': 'Anna', 'addresses': [ADDRESS]}, 'Test')}").text
    assert f'href="{MAPS[choice]}{QUERY}" target="_blank" rel="noreferrer"' in page
    assert 'class="menu map"' not in page
    assert all(start not in page for name, start in MAPS.items() if name != choice)


def test_an_unknown_map_service_is_refused(me, store):
    assert me.post("/settings/map", data={"map_service": "bing"}).status_code == 400
    assert store.map_service == "ask"


def test_without_an_address_there_is_no_map(me, service):
    page = me.get(f"/contacts/{service.create({'first_name': 'Anna'}, 'Test')}").text
    assert 'class="menu map"' not in page and "openstreetmap" not in page
