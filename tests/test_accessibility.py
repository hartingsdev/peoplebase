"""Every page is checked by axe, the rules of WCAG that a machine can judge, in light and in dark."""

from pathlib import Path

import axe_playwright_python
import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

AXE = (Path(axe_playwright_python.__file__).parent / "axe.min.js").read_text()
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]
ACTOR = "Test"


@pytest.fixture
def people(service):
    anna = service.create({"first_name": "Anna", "last_name": "Muster", "birthday": "1980-05-02"}, ACTOR)
    ben = service.create({"first_name": "Ben", "phones": [{"value": "+49 111", "label": "Mobile"}]}, ACTOR)
    service.set_relationship(ben, "child", anna, ACTOR)
    service.set_entry(anna, "moment", {"title": "Walk", "date": "2026-12-01"}, ACTOR)
    service.set_entry(anna, "fact", {"title": "Likes tea"}, ACTOR)
    return {"anna": anna, "ben": ben}


PATHS = [
    "/",
    "/people",
    "/people?view=to-complete",
    "/contacts/{anna}",
    "/contacts/{anna}/edit",
    "/new",
    "/calendar",
    "/promises",
    "/duplicates",
    "/network",
    "/history",
    "/settings",
    "/feedback",
    "/about",
    "/whats-new",
]


@pytest.fixture
def unrestricted(chromium, server):
    """Signed in, with the Content-Security-Policy off so that the checker can be put into the page."""
    context = chromium.new_context(viewport={"width": 1280, "height": 850}, base_url=server, bypass_csp=True)
    page = context.new_page()
    page.goto("/login")
    yield page
    context.close()


# Initials in a round picture are decoration and hidden from screen readers, the rule reads them as a visible label.
OFF = {"label-content-name-mismatch": {"enabled": False}}


def violations(page):
    page.add_script_tag(content=AXE)
    found = page.evaluate(
        "([tags, rules]) => axe.run(document, {runOnly: {type: 'tag', values: tags}, rules, resultTypes: ['violations']})",
        [TAGS, OFF],
    )["violations"]
    return [f"{v['id']} ({v['impact']}): {[n['target'][0] for n in v['nodes']][:3]}" for v in found]


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("path", PATHS)
def test_no_violations(unrestricted, people, path, scheme):
    unrestricted.emulate_media(color_scheme=scheme, reduced_motion="reduce")
    unrestricted.goto(path.format(**people))
    unrestricted.wait_for_load_state("networkidle")
    assert violations(unrestricted) == []


# --- The keyboard and the screen reader ---


def test_a_new_relationship_starts_at_the_person(browser, people):  # noqa: F811
    browser.goto(f"/contacts/{people['anna']}")
    browser.locator(".add-relationship summary").click()
    expect(browser.get_by_role("combobox", name="Person")).to_be_focused()


def test_the_focus_stays_in_the_section_after_adding(browser, people):  # noqa: F811
    browser.goto(f"/contacts/{people['anna']}")
    browser.locator(".add-relationship summary").click()
    browser.get_by_role("combobox", name="Person").fill("Zed")
    browser.get_by_role("combobox", name="Person").press("Enter")
    browser.get_by_label("Type of relationship").select_option("friend")
    browser.locator("#relationships").get_by_role("button", name="Add", exact=True).press("Enter")
    expect(browser.locator("#relationships .surroundings").first).to_be_visible()
    expect(browser.locator(".add-relationship summary")).to_be_focused()


def test_the_focus_stays_in_the_section_after_removing(browser, people):  # noqa: F811
    browser.goto(f"/contacts/{people['anna']}")
    browser.locator("#relationships .surroundings summary").click()
    browser.get_by_role("button", name="Remove relationship").press("Enter")
    expect(browser.locator("#relationships .surroundings")).to_have_count(0)
    expect(browser.locator(".add-relationship summary")).to_be_focused()


def test_the_suggestions_are_told_to_a_screen_reader(browser, people):  # noqa: F811
    browser.goto(f"/contacts/{people['anna']}")
    browser.locator(".add-relationship summary").click()
    field = browser.get_by_role("combobox", name="Person")
    field.fill("Ben")
    listbox = browser.get_by_role("listbox")
    expect(field).to_have_attribute("aria-controls", listbox.get_attribute("id"))
    for _ in range(2):
        marked = listbox.locator("[aria-selected=true]")
        expect(field).to_have_attribute("aria-activedescendant", marked.get_attribute("id"))
        field.press("ArrowDown")
    field.press("Escape")
    assert field.get_attribute("aria-activedescendant") is None


def test_after_saving_the_message_has_the_focus(browser, people):  # noqa: F811
    browser.goto(f"/contacts/{people['anna']}/edit")
    browser.get_by_label("First name").press("Enter")
    message = browser.get_by_role("status").filter(has_text="Saved.")
    expect(message).to_be_focused()


def test_a_persons_page_has_one_top_heading(browser, people):  # noqa: F811
    top = browser.get_by_role("heading", level=1)
    browser.goto(f"/contacts/{people['anna']}")
    expect(top).to_have_text("Anna Muster")
    browser.goto("/people")
    expect(top).to_have_count(1)
    browser.locator("#results a[data-person]").filter(has_text="Ben").click()
    expect(top).to_have_text("Ben")
    browser.go_back()
    expect(top).to_have_count(1)


def test_a_person_in_the_network_shows_the_focus(browser, people):  # noqa: F811
    browser.goto("/network")
    ring = browser.locator("#network .node[tabindex='0'] .ring")
    expect(ring).to_have_count(1)
    before = ring.evaluate("e => getComputedStyle(e).strokeWidth")
    for _ in range(60):
        browser.keyboard.press("Tab")
        if browser.evaluate("document.activeElement.classList.contains('node')"):
            break
    focused = browser.locator("#network .node:focus .ring")
    expect(focused).to_have_css("stroke-width", "3.5px")
    assert before != "3.5px"
