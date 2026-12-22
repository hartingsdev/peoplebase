"""Light or dark: each account can choose, otherwise the device decides."""

import re

import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_network import wait_until_still

PAGES = ("/", "/people", "/network", "/settings", "/contacts/nobody")


def html_tag(response):
    return re.search(r"<html[^>]*>", response.text)[0]


def theme_colors(response):
    return re.findall(r'<meta name="theme-color" content="(#\w+)"', response.text)


def test_the_device_decides_unless_chosen_otherwise(me):
    for path in PAGES:
        response = me.get(path)
        assert "data-theme" not in html_tag(response), path
        assert theme_colors(response) == ["#f7f6f4", "#101114"]


@pytest.mark.parametrize("choice, color", [("light", "#f7f6f4"), ("dark", "#101114")])
def test_a_choice_applies_to_every_page_from_the_first_byte(me, choice, color):
    response = me.post("/settings/appearance", data={"theme": choice})
    assert response.url.path == "/settings"
    assert re.search(rf'name="theme" value="{choice}"[^>]*aria-current="true"', response.text)
    for path in PAGES:  # also the page that says something doesn't exist
        response = me.get(path)
        assert f'data-theme="{choice}"' in html_tag(response), path
        assert theme_colors(response) == [color]
    me.post("/settings/appearance", data={"theme": ""})
    assert "data-theme" not in html_tag(me.get("/"))


def test_an_unknown_appearance_is_refused(me):
    assert me.post("/settings/appearance", data={"theme": "pink"}).status_code == 400
    assert "data-theme" not in html_tag(me.get("/"))


# --- Colours ---

# What a colour looks like painted on the background, whatever way the style sheet wrote it.
RATIO = """([selector, property, behind]) => {
  const pixel = (...colors) => {
    const c = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d");
    for (const color of colors) { c.fillStyle = color; c.fillRect(0, 0, 1, 1); }
    return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3);
  };
  const light = (rgb) => rgb.map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const e = document.querySelector(selector), back = getComputedStyle(document.querySelector(behind)).backgroundColor;
  const [a, b] = [light(pixel(back, getComputedStyle(e)[property])), light(pixel(back))].sort((p, q) => q - p);
  return (a + 0.05) / (b + 0.05);
}"""


def ratio(page, selector, property_="color", behind="#stage"):
    return page.evaluate(RATIO, [selector, property_, behind])


def use(page, service, theme):
    page.goto("/settings")
    page.locator(f'button[name=theme][value="{theme}"]').click()
    page.wait_for_load_state()


@pytest.fixture
def people(service):
    uid = {
        n: service.create({"first_name": n, "circles": ["Choir"]}, "Test")
        for n in ("Ada", "Bo", "Cy", "Di", "Eve")
    }
    service.set_me(uid["Ada"])
    for a, kind, b in (
        ("Ada", "parent", "Bo"),
        ("Ada", "spouse", "Cy"),
        ("Di", "friend", "Ada"),
        ("Di", "colleague", "Cy"),
        ("Eve", "neighbour", "Ada"),
        ("Eve", "date", "Di"),
    ):
        service.set_relationship(uid[a], kind, uid[b], "Test")
    return uid


@pytest.mark.parametrize(
    "device, choice", [("dark", "light"), ("light", "dark"), ("light", ""), ("dark", "")]
)
def test_the_network_is_light_or_dark_like_the_rest(browser, service, people, device, choice):  # noqa: F811
    browser.emulate_media(color_scheme=device)
    use(browser, service, choice)
    browser.goto("/network")
    wait_until_still(browser)
    dark = (choice or device) == "dark"
    brightness = "e => getComputedStyle(e).color.match(/\\d+/g).slice(0, 3).reduce((a, b) => +a + +b, 0)"
    assert (browser.locator("#stage").evaluate(brightness) > 384) == dark  # light text on a dark stage
    body = "getComputedStyle(document.body).backgroundColor.match(/\\d+/g).slice(0, 3).reduce((a, b) => +a + +b, 0)"
    assert (browser.evaluate(body) < 384) == dark  # no dark strip under the light network on a phone
    # Text has to be readable, lines and the colours of the kinds have to be seen.
    for selector, property_ in (
        ("#network .node .name", "fill"),
        ("#network-search input", "color"),
        ("#network-filter [data-hide]", "color"),
    ):
        assert ratio(browser, selector, property_) >= 4.5, selector
    for group in range(5):
        line = f"#network .background .line.g{group}"
        if browser.locator(line).count():
            assert ratio(browser, line, "stroke") >= 3, line
    assert ratio(browser, "#network .background .line.g0", "stroke") >= 4  # families stand out
    assert ratio(browser, "#network .family-name, #network .node .name", "fill") >= 4.5


def test_what_opens_over_the_light_network_is_readable(browser, service, people):  # noqa: F811
    use(browser, service, "light")
    browser.set_viewport_size({"width": 390, "height": 800})
    browser.goto("/network")
    wait_until_still(browser)
    browser.locator('#network .node[aria-label^="Bo"]').evaluate("e => e.focus({ focusVisible: true })")
    expect(browser.locator("#network-card")).to_be_visible()
    for selector in ("#network-card strong", "#network-card .relation", "#network-card li"):
        assert ratio(browser, selector, behind="#network-card") >= 4.5, selector
    browser.locator("#network-filter-toggle").click()
    assert ratio(browser, "#network-switches [data-hide]", behind="#network-switches") >= 4.5
    browser.goto(f"/network?person={people['Bo']}")
    browser.locator("#network-content h1").wait_for()
    assert ratio(browser, "#network-content h1", behind="#network-person") >= 4.5


def test_the_loading_text_is_readable_on_the_light_network(browser, service, people):  # noqa: F811
    use(browser, service, "light")
    held = []
    browser.route("**/static/network.js", held.append)
    browser.goto("/network", wait_until="commit")
    expect(browser.locator("#network-loading")).to_be_visible()
    assert ratio(browser, "#network-loading p") >= 4.5
    held[0].continue_()
    wait_until_still(browser)
