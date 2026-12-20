"""Settings: access for devices and agents, how long it is valid, and the menu that folds."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from helpers import Device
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
    assert Store(store.file.parent).check_key(secret, "dav")


# --- The page ---


def test_creating_and_renewing_on_the_page(me, store):
    page = me.post("/settings", data={"name": "Phone", "kind": "dav", "valid_days": "90"}).text
    assert "Phone is ready" in page and "Valid until" in page
    number = store.list_keys()[0]["id"]
    page = me.post(f"/settings/access/{number}/renew", data={"valid_days": ""}).text
    secret = page.split("<code>")[1].split("</code>")[0]
    assert store.check_key(secret, "dav") and store.list_keys()[0]["expires"] is None
    assert secret not in me.get("/settings").text
    assert me.post("/settings/access/999/renew", data={"valid_days": ""}).status_code == 404


@pytest.mark.parametrize("days", ["-1", "0", "x", "31"])
def test_only_the_offered_periods_are_accepted(me, store, days):
    assert me.post("/settings", data={"name": "a", "kind": "dav", "valid_days": days}).status_code == 400
    assert store.list_keys() == []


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
    button, circles = browser.locator("#menu-toggle"), browser.locator(".sidebar .group")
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


@pytest.mark.parametrize("width", [360, 390, 901, 1100])
def test_every_label_fits_into_the_small_menu(browser, service, width):  # noqa: F811
    service.set_language("de")  # the longer words
    browser.set_viewport_size({"width": width, "height": 800})
    browser.goto("/settings")
    items = browser.locator(".sidebar .nav-item:visible")
    assert items.count() == 5
    cut = items.locator("span").evaluate_all(
        "es => es.filter(e => e.scrollWidth > e.clientWidth).map(e => e.innerText)"
    )
    assert cut == []
    box = browser.locator(".sidebar").bounding_box()
    assert min(box["width"], box["height"]) < 90
