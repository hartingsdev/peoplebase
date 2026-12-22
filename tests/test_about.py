"""The licence, the third-party notices and the page that shows them."""

import importlib.util
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase.about import LICENSE_URL, SOURCE_URL

ROOT = Path(__file__).parent.parent
LICENSES = ROOT / "src" / "peoplebase" / "licenses.json"


def notices():
    spec = importlib.util.spec_from_file_location("notices", ROOT / "scripts" / "notices.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_notices_match_the_locked_dependencies():
    """Fails when a dependency changes without `uv run python scripts/notices.py` afterwards."""
    markdown, listing = notices().build()
    assert (ROOT / "THIRD-PARTY-NOTICES.md").read_text() == markdown
    assert LICENSES.read_text() == listing


# What can be combined with a program under the AGPL-3.0-only. GPL-3.0-or-later is allowed by section 13 of both.
COMPATIBLE = {
    "MIT",
    "MIT-0",
    "MIT-CMU",
    "ISC",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "Apache-2.0",
    "Apache-2.0 OR BSD-3-Clause",
    "MPL-2.0",
    "PSF-2.0",
    "GPL-3.0-or-later",
    "OFL-1.1",
}


def test_every_licence_works_with_the_agpl():
    packages = json.loads(LICENSES.read_text())
    assert {p["license"] for p in packages} <= COMPATIBLE
    names = {p["name"] for p in packages}
    assert {"radicale", "starlette", "Inter"} <= names
    assert not names & {"pytest", "ruff", "playwright"}  # only what the app ships with


# --- The page ---


def test_the_page_names_version_licence_source_and_packages(me):
    page = me.get("/about").text
    assert "Version 1.2.3" in page
    assert f'href="{SOURCE_URL}"' in page and f'href="{LICENSE_URL}"' in page
    assert "GNU Affero General Public License" in page
    assert "radicale" in page and "GPL-3.0-or-later" in page and "OFL-1.1" in page
    assert 'href="/about"' in me.get("/settings").text


@pytest.mark.parametrize("language", ["de"])
def test_the_page_in_german(me, language):
    page = me.get("/about").text
    assert "Quellcode" in page and "radicale" in page


@pytest.mark.parametrize("width", [390, 1280])
def test_the_page_fits_a_phone(browser, width):  # noqa: F811
    browser.set_viewport_size({"width": width, "height": 800})
    browser.goto("/settings")
    browser.get_by_role("link", name="About and licences").click()
    expect(browser.get_by_role("heading", name="About and licences")).to_be_visible()
    browser.locator(".packages summary").click()
    expect(browser.get_by_role("link", name="radicale")).to_be_visible()
    assert browser.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_there_is_a_way_back_to_the_settings(me):
    assert 'class="quiet page-back" href="/settings"' in me.get("/about").text


@pytest.mark.parametrize("path", ["/settings", "/about"])
def test_only_the_content_scrolls_not_the_window(browser, path):  # noqa: F811
    browser.goto(path)
    browser.set_viewport_size({"width": 1280, "height": 500})
    browser.evaluate("document.querySelector('main').scrollTop = 1e6")
    assert browser.evaluate("document.documentElement.scrollHeight <= innerHeight")
