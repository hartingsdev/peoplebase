"""The page "What's new", its notes and the dot that points to it after an update."""

import importlib.util
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase import whats_new
from peoplebase.accounts import Accounts, account_id
from peoplebase.i18n import in_language, q

ROOT = Path(__file__).parent.parent
DOT = 'class="news-dot"'


@pytest.fixture
def two_releases(monkeypatch):
    monkeypatch.setattr(whats_new, "NOTES", (("9.1.0", (q("Newer thing"),)), ("9.0.0", (q("Older thing"),))))


def test_the_notes_are_newest_first():
    versions = [tuple(map(int, version.split("."))) for version, _ in whats_new.NOTES]
    assert versions == sorted(set(versions), reverse=True)
    assert all(notes for _, notes in whats_new.NOTES)


def test_the_release_script_reads_the_same_versions():
    spec = importlib.util.spec_from_file_location("release", ROOT / "scripts" / "release.py")
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)
    source = (ROOT / release.NOTES).read_text(encoding="utf-8")
    assert release.noted_versions(source) == {version for version, _ in whats_new.NOTES}


def test_the_page_lists_the_versions_newest_first(two_releases, me):
    page = me.get("/whats-new").text
    assert page.index("Version 9.1.0") < page.index("Newer thing") < page.index("Version 9.0.0")
    assert "Older thing" in page
    assert 'href="/whats-new"' in me.get("/about").text


@pytest.mark.parametrize("language", ["de"])
def test_the_page_in_german(me, language):
    page = me.get("/whats-new").text
    first = whats_new.NOTES[0][1][0]
    for text in ("What’s new", first):
        assert in_language("de", text) != text and in_language("de", text) in page


def test_the_dot_stays_until_the_page_was_opened(me):
    assert DOT in me.get("/").text
    about = me.get("/about").text
    assert about.count(DOT) == 2  # on "Settings" in the menu and on the link to the page
    assert DOT not in me.get("/whats-new").text
    assert DOT not in me.get("/").text and DOT not in me.get("/about").text


def test_the_dot_comes_back_with_the_next_release(me, monkeypatch):
    me.get("/whats-new")
    monkeypatch.setattr(whats_new, "NOTES", (("9.0.0", (q("Newer thing"),)), *whats_new.NOTES))
    assert DOT in me.get("/").text


def test_a_new_account_has_nothing_to_catch_up_on(tmp_path):
    account = Accounts(tmp_path).open("somebody")
    assert not account.store.has_news()


def test_an_account_from_before_has_news_and_reads_them_only_for_itself(tmp_path):
    (tmp_path / "accounts" / account_id("old")).mkdir(parents=True)
    (tmp_path / "accounts" / account_id("older")).mkdir()
    accounts = Accounts(tmp_path)
    old, older = accounts.open("old"), accounts.open("older")
    assert old.store.has_news() and older.store.has_news()
    old.store.see_news()
    assert not old.store.has_news() and older.store.has_news()
    assert not Accounts(tmp_path).open("old").store.has_news()  # still after a restart


@pytest.mark.parametrize("width", [390, 800, 1280])
def test_the_dot_leads_to_the_page(browser, width):  # noqa: F811
    browser.set_viewport_size({"width": width, "height": 800})
    browser.goto("/")
    dot = browser.locator(".news-dot")
    expect(dot).to_be_visible()
    browser.get_by_role("link", name=re.compile("Settings.*What’s new")).click()
    browser.get_by_role("link", name="About and licences").click()
    browser.get_by_role("main").get_by_role("link", name="What’s new").click()
    expect(browser.get_by_role("heading", name="What’s new")).to_be_visible()
    expect(dot).to_have_count(0)
    assert browser.evaluate("document.documentElement.scrollWidth <= innerWidth")
    browser.get_by_role("main").get_by_role("link", name="Back").click()
    expect(browser.get_by_role("heading", name="About and licences")).to_be_visible()
