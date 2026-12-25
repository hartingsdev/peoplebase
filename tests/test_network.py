"""The network: how it arranges itself and how to move around in it. Everything runs in the browser."""

import math
from itertools import combinations

import network_samples as samples
import pytest
from helpers import choose_person
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

ARRANGE = """async ([data, tall, previous, center]) => {
  const { arrange } = await import("/static/network-layout.js");
  const start = performance.now();
  return { ...arrange(data.nodes, data.edges, { tall, previous, center }), duration: performance.now() - start };
}"""
SURROUNDINGS = """async ([data, center, aspect]) => {
  const o = await import("/static/network-layout.js");
  return o.surroundings(center, data.edges, o.arrange(data.nodes, data.edges).positions, aspect);
}"""


@pytest.fixture
def arrange(scripts):
    def run(edges, names=(), tall=False, previous=None, owner=None):
        data = samples.as_data(edges, names)
        center = next((n for n, k in enumerate(data["nodes"]) if k["slug"] == owner), -1)
        result = scripts.tab().evaluate(ARRANGE, [data, tall, previous or {}, center])
        result["position"] = {
            k["slug"]: (o["x"], o["y"]) for k, o in zip(data["nodes"], result["positions"], strict=True)
        }
        return result

    return run


def no_overlap(positions):
    return all(abs(a[0] - b[0]) >= 60 or abs(a[1] - b[1]) >= 60 for a, b in combinations(positions, 2))


# --- Layout ---


@pytest.mark.parametrize("tall", [False, True])
def test_family_stands_by_generation_and_couples_side_by_side(arrange, tall):
    position = arrange(samples.RELATIONSHIPS, tall=tall)["position"]
    assert no_overlap(position.values())
    for a, kind, b in samples.RELATIONSHIPS:
        if kind in ("parent", "grandparent", "aunt_uncle"):
            assert position[a][1] < position[b][1], f"{a} isn't above {b}"
        elif kind in ("spouse", "sibling", "cousin"):
            assert position[a][1] == position[b][1]
        if kind == "spouse":
            between = [
                n
                for n, (x, y) in position.items()
                if y == position[a][1] and position[a][0] < x < position[b][0]
            ]
            assert not between and abs(position[a][0] - position[b][0]) < 100


def test_an_engaged_couple_stands_side_by_side(arrange):
    edges = [("Ada", "parent", "Cy"), ("Bo", "parent", "Dina"), ("Cy", "engaged", "Dina")]
    edges += [("Ada", "parent", "Eve"), ("Bo", "parent", "Finn")]
    position = arrange(edges)["position"]
    assert position["Cy"][1] == position["Dina"][1]
    assert abs(position["Cy"][0] - position["Dina"][0]) < 100


def test_generations_are_counted_from_the_owner(arrange):
    result = arrange(samples.RELATIONSHIPS, owner="Jan")
    (family,) = (g for g in result["groups"] if g["rows"])
    level = {row["y"]: row["level"] for row in family["rows"]}
    assert list(level.values()) == [2, 1, 0, -1]
    for name, expected in {"Walter": 2, "Ute": 1, "Elif": 1, "Jan": 0, "Nina": 0, "Ida": -1}.items():
        assert level[result["position"][name][1]] == expected
    assert family["label"]["x"] < family["left"]


def test_without_the_owner_nobody_invents_a_point_of_view(arrange):
    for owner in (None, "Cem"):
        (family,) = (g for g in arrange(samples.RELATIONSHIPS, owner=owner)["groups"] if g["rows"])
        assert [row["level"] for row in family["rows"]] == [None] * 4
        assert family["label"] is None


def test_one_generation_is_no_family_tree(arrange):
    for edges in ([("A", "spouse", "B"), ("C", "sibling", "A")], [("A", "friend", "B")], []):
        assert not any(g["rows"] for g in arrange(edges, ["A"], owner="A")["groups"])


def test_family_lines_do_not_cross(arrange):
    """Siblings stand together, and no family pushes its way into another one."""
    position = arrange(samples.RELATIONSHIPS)["position"]
    parents = {}
    for a, kind, b in samples.RELATIONSHIPS:
        if kind == "parent":
            parents.setdefault(b, []).append(a)
    strokes = [
        (sum(position[e][0] for e in es) / 2, position[k][0], position[k][1]) for k, es in parents.items()
    ]
    crossings = [
        (p, q) for p, q in combinations(strokes, 2) if p[2] == q[2] and (p[0] - q[0]) * (p[1] - q[1]) < -1
    ]
    assert crossings == []


def test_friends_and_work_stand_outside_the_family(arrange):
    result = arrange(samples.RELATIONSHIPS)
    position = result["position"]
    outside = {"Cem", "Oskar", "Greta", "Marek", "Özlem"}
    for f in outside:
        for name in position.keys() - outside:
            dx, dy = abs(position[f][0] - position[name][0]), abs(position[f][1] - position[name][1])
            assert dx >= 115 or dy >= 140, f"{f} stands in the family next to {name}"


def test_same_data_same_picture_and_derived_relationships_change_nothing(arrange):
    first = arrange(samples.RELATIONSHIPS)["position"]
    assert arrange(samples.RELATIONSHIPS[::-1])["position"] == first
    assert arrange([*samples.RELATIONSHIPS, ("Ruth", "grandparent", "Tim")])["position"] == first


@pytest.mark.parametrize(
    "new",
    [
        ("New", "friend", "Mia"),
        ("New", "child", "Sabine"),
        ("New", "partner", "Lea"),
        ("Cem", "friend", "Lea"),
    ],
)
def test_a_new_relationship_does_not_shuffle_everything(arrange, new):
    def rows(position):
        names = [n for n in samples.FAMILIES if n not in ("Cem", "Oskar", "Greta", "Marek", "Özlem")]
        lines = {}
        for n in sorted(names, key=lambda n: position[n][0]):
            lines.setdefault(position[n][1] - position["Jan"][1], []).append(n)
        return lines

    first = arrange(samples.RELATIONSHIPS)["position"]
    afterwards = arrange([*samples.RELATIONSHIPS, new], previous=first)["position"]
    assert rows(afterwards) == rows(first)
    # Friends and work stay on their side too.
    for name in ("Cem", "Oskar", "Greta", "Marek", "Özlem"):
        assert (
            math.dist(
                [afterwards[name][n] - afterwards["Jan"][n] for n in (0, 1)],
                [first[name][n] - first["Jan"][n] for n in (0, 1)],
            )
            < 260
        ), name
    assert arrange(samples.RELATIONSHIPS, previous=first)["position"] == first


@pytest.mark.parametrize(
    "edges",
    [
        [],
        [("A", "friend", "B")],
        [("A", "parent", "B"), ("B", "parent", "C"), ("C", "parent", "A")],
        [("A", "parent", "B"), ("B", "parent", "A"), ("A", "spouse", "B")],
        [("A", "partner", x) for x in "BCDEF"] + [("B", "partner", "C")],
        [("A", "parent", "B"), ("A", "sibling", "B"), ("A", "grandchild", "B"), ("C", "ex", "A")],
        [(a, "sibling", b) for a, b in combinations("ABCDEFG", 2)],
        samples.HUB,
    ],
)
def test_contradictory_and_special_data(arrange, edges):
    result = arrange(edges, ["A"])
    assert all(math.isfinite(w) for o in result["position"].values() for w in o)
    # Whoever has no relationship isn't drawn and has no place of their own.
    drawn = [i for g in result["groups"] for i in g["people"]]
    assert no_overlap([(result["positions"][i]["x"], result["positions"][i]["y"]) for i in drawn])
    assert "NaN" not in str(result)


@pytest.mark.parametrize("count, at_most", [(30, 400), (200, 1500)])
def test_many_people(arrange, count, at_most):
    names, edges = samples.many(count)
    result = arrange(edges, names)
    assert len(result["position"]) == count and no_overlap(result["position"].values())
    assert result["duration"] < at_most * samples.PATIENCE


def test_derived_relationships_are_not_drawn(arrange):
    """Grandmother, uncle and cousin follow from the family tree. Lines of their own would only clutter it."""
    without = [
        k for k in samples.RELATIONSHIPS if k[1] not in ("sibling", "grandparent", "aunt_uncle", "cousin")
    ]
    assert len(arrange(samples.RELATIONSHIPS)["lines"]) == len(arrange(without)["lines"])
    alone = [("Grandma", "grandparent", "Child")]
    assert len(arrange(alone)["lines"]) == 1


# --- One person and their surroundings ---


@pytest.mark.parametrize("aspect", [0.6, 1, 1.5])
def test_surroundings_older_above_younger_below_without_overlap(scripts, aspect):
    data = samples.as_data(samples.HUB)
    names = [k["slug"] for k in data["nodes"]]
    ring = scripts.tab().evaluate(SURROUNDINGS, [data, names.index("Hub"), aspect])
    position = {names[p["i"]]: (p["x"], p["y"]) for p in ring["places"]}
    assert len(position) == 15 and no_overlap(
        [*position.values(), (0, 0), (ring["plus"]["x"], ring["plus"]["y"])]
    )
    for a, kind, b in samples.HUB:
        if kind in ("child", "grandchild", "niece_nephew"):
            assert position[b][1] < -30, b
        if kind == "parent":
            assert position[b][1] > 30, b


def test_path_between_two_people(scripts):
    data = samples.as_data(samples.RELATIONSHIPS, ["Alone"])
    names = [k["slug"] for k in data["nodes"]]
    search = """async ([edges, a, b]) => (await import("/static/network-layout.js")).findPath(edges, a, b)"""

    def path(a, b):
        found = scripts.tab().evaluate(search, [data["edges"], names.index(a), names.index(b)])
        return found and [names[i] for i in found]

    assert path("Emil", "Oskar") == ["Emil", "Jan", "Cem", "Oskar"]
    assert path("Emil", "Alone") is None
    assert path("Jan", "Sara") == ["Jan", "Sara"]


# --- Interaction ---


@pytest.fixture
def family(service):
    return samples.create(service)


def wait_until_still(page):
    page.locator("#stage.ready:not([data-moving])").wait_for()


def person(page, name):
    """The circle of a person who is currently visible."""
    return page.locator(f'#network .node:not(.gone, .bead)[aria-label^="{name}"]')


def roles(page):
    return sorted(filter(None, page.locator("#network .node:not(.gone) .role").all_text_contents()))


def test_opening_a_person_moving_on_and_going_back(browser, family):  # noqa: F811
    browser.goto("/network")
    person(browser, "Emil").click()
    browser.locator("#network-content h1", has_text="Emil Sommer").wait_for()
    wait_until_still(browser)
    assert roles(browser) == ["Father", "Mother"]
    expect(person(browser, "Walter")).to_have_count(0)
    assert browser.url.endswith(f"/network?person={family['Emil']}")
    person(browser, "Jan").click()
    browser.locator("#network-content h1", has_text="Jan Sommer").wait_for()
    browser.locator("#network-all").click()
    wait_until_still(browser)
    expect(person(browser, "Walter")).to_be_visible()
    expect(browser.locator("#network-person")).to_be_hidden()
    browser.go_back()
    browser.locator("#network-content h1", has_text="Jan Sommer").wait_for()


def test_connecting_with_the_keyboard_only(browser, service, family):  # noqa: F811
    browser.goto(f"/network?person={family['Lena']}")
    browser.locator("#network .plus").focus()
    browser.keyboard.press("Enter")
    expect(browser.locator("#network-question")).to_contain_text("Who belongs to Lena?")
    expect(browser.locator("#network-search input")).to_be_focused()
    browser.keyboard.type("sabi")
    browser.keyboard.press("Enter")
    selection = browser.locator("#network-pair select")
    expect(browser.locator("#network-pair")).to_contain_text("Not connected yet.")
    selection.select_option(label="Lena is the child of Sabine")
    expect(browser.locator("#network-pair .inverse")).to_have_text("Sabine is the mother of Lena.")
    selection.focus()
    browser.keyboard.press("Tab")
    browser.keyboard.press("Enter")
    browser.locator("#network-content h1", has_text="Lena").wait_for()
    wait_until_still(browser)
    assert roles(browser) == ["Mother"]
    assert [(b["name"], b["kind"]) for b in service.contact(family["Lena"])["relationships"]] == [
        ("Sabine Berger", "parent")
    ]
    browser.keyboard.press("Escape")
    expect(browser.locator("#network-alone > summary")).to_have_text("11 not connected yet")
    expect(person(browser, "Lena")).to_be_focused()


def test_every_kind_is_offered_as_a_sentence_and_saved_that_way(browser, service):  # noqa: F811
    from peoplebase.relationships import KINDS

    uid = samples.create(service, {}, [("Ada", "friend", "Bo")], [])
    browser.goto(f"/network?person={uid['Ada']}&with={uid['Bo']}")
    sentences = browser.locator("#network-pair select option:not([value=''])")
    expect(sentences).to_have_count(len(KINDS))  # filled in once the network is drawn
    assert sorted(sentences.evaluate_all("e => e.map((o) => o.value)")) == sorted(KINDS)
    assert all("Ada" in s and "Bo" in s and "{" not in s for s in sentences.all_text_contents())
    expect(browser.locator("#network-pair li")).to_have_text(["Ada and Bo are friends."])
    browser.locator("#network-pair select").select_option("mentor")
    browser.locator("#network-pair button").click()
    browser.locator("#network-content h1", has_text="Ada").wait_for()
    assert {b["kind"] for b in service.contact(uid["Bo"])["relationships"]} == {"mentor", "friend"}


def test_how_two_people_are_connected(browser, family):  # noqa: F811
    browser.goto(f"/network?person={family['Emil']}&with={family['Oskar']}")
    expect(browser.locator("#network-pair h2")).to_have_text("Emil and Oskar")
    expect(browser.locator("#network-pair .how")).to_have_text("Connected through Jan and Cem.")
    expect(browser.locator("#network-pair li")).to_have_text(
        ["Emil is the son of Jan.", "Jan and Cem are close friends.", "Cem and Oskar are friends."]
    )


def test_removing_a_relationship_in_the_person_view_stays_in_the_network(browser, service, family):  # noqa: F811
    browser.goto(f"/network?person={family['Greta']}")
    browser.evaluate("window.samePage = true")
    browser.locator("#network-content .surroundings li").hover()
    browser.locator("#network-content .surroundings summary").click()
    browser.get_by_role("button", name="Remove relationship").click()
    expect(browser.locator("#network-content .surroundings")).to_have_count(0)
    assert browser.evaluate("window.samePage") and "/network" in browser.url
    assert service.contact(family["Greta"])["relationships"] == []


def test_error_while_connecting_appears_in_the_form(browser, service, family):  # noqa: F811
    browser.goto(f"/network?person={family['Lena']}&with={family['Tom']}")
    service.delete(family["Tom"], "Phone")
    browser.locator("#network-pair select").select_option("friend")
    browser.locator("#network-pair button").click()
    expect(browser.locator("#network-pair .error")).to_contain_text("doesn’t exist")
    browser.allowed_errors = ("404",)


def test_filter_and_circle(browser, family):  # noqa: F811
    browser.goto("/network")
    bright = browser.locator("#network .node:not(.gone, .dimmed)")
    expect(bright).to_have_count(27)
    browser.keyboard.press("/")
    browser.keyboard.type("choir")
    expect(browser.locator("#network-results [role=option]")).to_have_count(1)
    browser.keyboard.press("Enter")
    expect(bright).to_have_count(1)
    browser.locator("#network-filter [data-circle]").click()
    expect(bright).to_have_count(27)


def test_arrow_keys_go_to_the_next_person(browser, family):  # noqa: F811
    browser.goto("/network")
    person(browser, "Emil").focus()
    browser.keyboard.press("ArrowUp")
    above = browser.evaluate("document.activeElement.getAttribute('aria-label')")
    assert above in ("Jan Sommer", "Sara Demir")
    browser.keyboard.press("ArrowDown")
    assert browser.evaluate("document.activeElement.getAttribute('aria-label')") in (
        "Emil Sommer",
        "Ida Sommer",
    )
    assert browser.locator('#network .node[tabindex="0"]').count() == 1
    browser.keyboard.press("Enter")
    browser.locator("#network-content h1").wait_for()


def test_list_instead_of_picture(browser, family):  # noqa: F811
    browser.goto("/network")
    browser.locator("#as-list").click()
    emil = browser.locator("#network-list > ul > li", has=browser.locator("a", has_text="Emil Sommer"))
    expect(emil.locator("li")).to_have_text(["Father Jan Sommer", "Mother Sara Demir"])
    emil.locator("a").click()
    browser.locator("#network-content h1", has_text="Emil").wait_for()
    expect(browser.locator("#network-list")).to_be_hidden()


@pytest.mark.parametrize("width", [390, 1280])
def test_the_page_opens_with_the_drawing_not_the_list(browser, family, width):  # noqa: F811
    browser.set_viewport_size({"width": width, "height": 800})
    held = []
    browser.route("**/static/network.js", held.append)
    browser.goto("/network", wait_until="commit")
    browser.locator("#network-list").wait_for(state="attached")
    # While the script is still on its way, the place of the drawing is kept and the list waits.
    browser.wait_for_timeout(300)
    expect(browser.locator("#network-list")).to_be_hidden()
    expect(browser.locator("#network")).to_be_visible()
    held[0].continue_()
    wait_until_still(browser)
    expect(browser.locator("#network-list")).to_be_hidden()
    drawing = browser.locator("#network").bounding_box()
    assert drawing["y"] < 80 and drawing["height"] > 400
    for name in ("Emil", "Walter", "Cem"):
        disc = person(browser, name).locator(".disc").bounding_box()
        assert (
            0 <= disc["x"] and disc["x"] + disc["width"] <= width and 0 <= disc["y"] <= 800 - disc["height"]
        )
    browser.locator("#as-list").click()
    expect(browser.locator("#network-list")).to_be_visible()


def test_without_javascript_the_list_is_there(browser, family):  # noqa: F811
    context = browser.context.browser.new_context(
        java_script_enabled=False,
        base_url=browser.url.split("/login")[0],
        storage_state=browser.context.storage_state(),
    )
    page = context.new_page()
    page.goto("/network")
    expect(page.locator("#network-list a", has_text="Emil Sommer")).to_be_visible()
    expect(page.locator("#network")).to_be_hidden()
    context.close()


def test_names_are_only_text(browser, service):  # noqa: F811
    evil = "<img src=x onerror=alert(1)>"
    a = service.create({"first_name": evil, "last_name": "<b>A"}, "Test")
    b = service.create({"first_name": "Bo", "circles": [evil]}, "Test")
    service.set_relationship(a, "friend", b, "Test")
    browser.goto(f"/network?person={a}&with={b}")
    expect(browser.locator("#network-pair h2")).to_have_text(f"{evil} and Bo")
    browser.keyboard.press("/")
    browser.keyboard.type("<img")
    expect(browser.locator("#network-results [role=option]").first).to_contain_text(evil)
    assert browser.locator("#stage img[src=x], #stage b").count() == 0


def test_everything_fits_on_a_phone_and_can_be_tapped(browser, family):  # noqa: F811
    browser.set_viewport_size({"width": 390, "height": 844})
    for path in (
        "/network",
        f"/network?person={family['Jan']}",
        f"/network?person={family['Emil']}&with={family['Oskar']}",
    ):
        browser.goto(path)
        wait_until_still(browser)
        assert browser.evaluate("document.documentElement.scrollWidth") <= 390
        too_small = browser.locator("#stage :is(button, select, .alone a, .search)").evaluate_all(
            "es => es.filter(e => e.checkVisibility() && !e.closest('#network-content') && !e.matches('.grip'))"
            ".map(e => [e.outerHTML.slice(0, 60), e.getBoundingClientRect()])"
            ".filter(([, r]) => r.width < 43.5 || r.height < 43.5).map(([t]) => t)"
        )
        assert too_small == []
    browser.goto(f"/network?person={family['Jan']}")
    wait_until_still(browser)
    sheet = browser.locator("#network-person").bounding_box()
    for name in ("Emil", "Petra", "Lea", "Cem", "Walter"):
        position = person(browser, name).locator(".disc").bounding_box()
        assert (
            position["x"] >= 0
            and position["x"] + position["width"] <= 390
            and position["y"] + position["height"] < sheet["y"]
        )
    browser.locator("#network-grip").click()
    expect(browser.locator("#network-grip")).to_have_attribute("aria-expanded", "true")
    expect(browser.locator("#network-person")).to_have_class("network-person glass open")


def test_reduced_motion_jumps_at_once(browser, family):  # noqa: F811
    browser.emulate_media(reduced_motion="reduce")
    browser.goto("/network")
    wait_until_still(browser)
    person(browser, "Lea").dispatch_event("click")
    assert browser.locator("#stage[data-moving]").count() == 0


def test_nothing_yet_and_nobody_connected_yet(browser, service):  # noqa: F811
    browser.goto("/network")
    expect(browser.locator(".network-stage")).to_contain_text("your network starts to grow here")
    service.create({"first_name": "Lena"}, "Test")
    browser.goto("/network")
    expect(browser.locator("#network-empty")).to_be_visible()
    browser.locator("#network-alone a:not([data-connect])").click()
    browser.locator("#network-content h1", has_text="Lena").wait_for()
    expect(browser.locator("#network .plus")).to_be_visible()


def lit(page):
    return {
        e.split(" ")[0] for e in page.locator("#network .node:not(.gone, .dimmed) .name").all_text_contents()
    }


@pytest.mark.parametrize("way", ["mouse", "keyboard", "touch"])
def test_the_family_name_lights_up_the_family(browser, family, way):  # noqa: F811
    browser.goto("/network")
    wait_until_still(browser)
    label = browser.locator("#network .family-name")
    expect(label).to_contain_text("Sommer and Berger family")
    box = label.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    if way == "mouse":
        browser.mouse.move(x - 60, y - 40)
        browser.mouse.move(x, y, steps=4)
    elif way == "keyboard":
        label.focus()
        browser.keyboard.press("Enter")
    else:
        label.dispatch_event("click", {"pointerType": "touch"})
    everyone = {n for n in samples.FAMILIES if n not in ("Cem", "Oskar", "Greta", "Marek", "Özlem")}
    assert lit(browser) == everyone
    # The lines of the tree light up, those to friends don't.
    count = browser.locator("#network .spokes path").count()
    assert count >= len(everyone) - 1
    family_lines = browser.locator("#network .background .line:not(.thread)").evaluate_all(
        "es => es.map(e => e.getAttribute('d')).join('')"
    )
    threads = browser.locator("#network .background .thread").evaluate_all(
        "es => es.map(e => e.getAttribute('d'))"
    )
    shown = browser.locator("#network .spokes path").evaluate_all("es => es.map(e => e.getAttribute('d'))")
    assert family_lines and not set(threads) & set(shown)
    if way == "mouse":
        browser.mouse.move(5, 5)
    elif way == "keyboard":
        browser.keyboard.press("Tab")
        browser.keyboard.press("Tab")
    else:
        label.dispatch_event("click", {"pointerType": "touch"})
    assert len(lit(browser)) == len(samples.FAMILIES)


def test_the_family_name_says_what_it_means(browser, family):  # noqa: F811
    browser.goto("/network")
    expect(browser.locator("#network .family-name title")).to_have_text(
        "22 people who are related or married to each other"
    )
    person(browser, "Jan").click()
    expect(browser.locator("#network .family-name")).to_be_hidden()


def test_people_without_a_connection_are_behind_a_button(browser, family):  # noqa: F811
    browser.goto("/network")
    wait_until_still(browser)
    button, people = (
        browser.locator("#network-alone > summary"),
        browser.locator("#network-alone a:not([data-connect])"),
    )
    expect(button).to_have_text("12 not connected yet")
    assert button.bounding_box()["height"] <= 46
    expect(people.first).to_be_hidden()
    button.click()
    expect(people).to_have_count(12)
    expect(people.first).to_be_visible()
    browser.keyboard.press("Escape")
    expect(people.first).to_be_hidden()
    expect(button).to_be_focused()
    button.click()
    browser.mouse.click(700, 120)
    expect(people.first).to_be_hidden()
    button.click()
    people.filter(has_text="Lena").click()
    browser.locator("#network-content h1", has_text="Lena").wait_for()
    browser.locator("#network-all").click()
    expect(people.first).to_be_hidden()


def test_same_first_names_get_the_last_name_added():
    from peoplebase.web import short_names

    def p(uid, first_name, last_name="", deceased=False):
        return {
            "uid": uid,
            "first_name": first_name,
            "last_name": last_name,
            "name": first_name or "Workshop",
            "deceased": deceased,
        }

    group = [p("1", "Anna", "Muster"), p("2", "Anna", "Brandt"), p("3", "Ernst", "Muster", True), p("4", "")]
    assert list(short_names(group).values()) == ["Anna M.", "Anna B.", "Ernst †", "Workshop"]


def test_arc_goes_over_someone_standing_in_between(arrange, scripts):
    """Three friends in a row, and the outer two know each other too."""
    previous = {"A": [0, 0], "B": [102, 0], "C": [204, 0]}
    lines = arrange([("A", "friend", "B"), ("B", "friend", "C"), ("A", "friend", "C")], previous=previous)
    position = lines["position"]
    row = sorted("ABC", key=lambda n: position[n][0])
    middles = scripts.tab().evaluate(
        """(paths) => paths.map((d) => {
          const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
          p.setAttribute("d", d);
          return p.getPointAtLength(p.getTotalLength() / 2).y;
        })""",
        [li["d"] for li in lines["lines"]],
    )
    assert len({y for _, y in position.values()}) == 1
    assert min(middles) - position[row[0]][1] <= -35  # Over the circle, not through it.


ON_LINE = """() => {
  const lines = [...document.querySelectorAll("#network .line")];
  for (const l of lines) l.style.strokeWidth = "6px";
  const beside = [];
  const paths = [...document.querySelectorAll("#network .spokes path")];
  for (const w of paths)
    for (let n = 0; n <= 20; n++) {
      const p = w.getPointAtLength((w.getTotalLength() * n) / 20);
      if (!lines.some((l) => l.isPointInStroke(p))) beside.push([p.x, p.y]);
    }
  for (const l of lines) l.style.strokeWidth = "";
  return { paths: paths.length, beside };
}"""


# How many drawn lines a person has. Uncles, cousins and grandparents have none of their own.
@pytest.mark.parametrize("name, lines", [("Özlem", 1), ("Cem", 2), ("Jan", 8), ("Petra", 6), ("Greta", 1)])
def test_pointing_with_the_mouse_highlights_existing_lines(browser, service, family, name, lines):  # noqa: F811
    browser.goto("/network")
    wait_until_still(browser)
    circle = person(browser, service.contact(family[name])["name"]).locator(".disc").bounding_box()
    x, y = circle["x"] + circle["width"] / 2, circle["y"] + circle["height"] / 2
    browser.mouse.move(x - 5, y - 5)
    browser.mouse.move(x, y)
    result = browser.evaluate(ON_LINE)
    assert result["paths"] == lines
    assert result["beside"] == []


def test_there_are_no_areas_behind_the_people(browser, family):  # noqa: F811
    browser.goto("/network")
    browser.locator("#network .line").first.wait_for(state="attached")
    assert browser.locator("#network .area").count() == 0


# --- What opens closes again, and everything can be reached ---


def test_opening_someone_closes_the_list_of_unconnected_people(browser, service):  # noqa: F811
    uid = samples.create(service)
    browser.goto("/network")
    wait_until_still(browser)
    alone = browser.locator("#network-alone")
    alone.locator("summary").click()
    alone.locator("a", has_text="Tom").click()
    expect(browser.locator("#network-content h1")).to_have_text("Tom Muster")
    expect(alone).not_to_have_attribute("open", "")
    browser.keyboard.press("Escape")
    expect(browser.locator("#network-person")).to_be_hidden()
    wait_until_still(browser)
    alone.locator("summary").click()
    browser.locator(f'#network a[href="/contacts/{uid["Marek"]}"]').dispatch_event("click")
    expect(alone).not_to_have_attribute("open", "")


def test_escape_ends_the_highlight_of_a_family(browser, service):  # noqa: F811
    samples.create(service)
    browser.goto("/network")
    wait_until_still(browser)
    browser.locator(".family-name").first.focus()
    browser.keyboard.press("Enter")
    assert browser.locator(".node.dimmed").count() > 0
    browser.keyboard.press("Escape")
    expect(browser.locator(".node.dimmed")).to_have_count(0)


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("width", [360, 390, 700])
def test_everything_below_the_network_is_on_the_screen(browser, service, width):  # noqa: F811
    samples.create(service)
    browser.set_viewport_size({"width": width, "height": 800})
    browser.goto("/network")
    wait_until_still(browser)
    alone = browser.locator("#network-alone")
    alone.locator("summary").click()
    parts = (*("#network-add-me", "#network-alone > summary", ".zoom"), "#network-alone > div")
    boxes = [browser.locator(p).bounding_box() for p in parts]
    assert all(b["x"] >= 0 and b["x"] + b["width"] <= width and b["y"] >= 0 for b in boxes)
    for n, a in enumerate(boxes[:3]):
        for b in boxes[n + 1 : 3]:
            apart_x = a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"]
            assert apart_x or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"]


# --- Generations ---


def test_generations_are_named_from_my_point_of_view(browser, service, family):  # noqa: F811
    labels = browser.locator("#network .generation")
    browser.goto("/network")
    wait_until_still(browser)
    # Nobody's point of view: no words, but the rows can be seen.
    expect(labels).to_have_count(0)
    expect(browser.locator("#network .generation-line")).to_have_count(4)
    service.set_me(family["Emil"])
    browser.goto("/network")
    wait_until_still(browser)
    expect(labels).to_have_text(["Great-grandparents", "Grandparents", "Parents", "Your generation"])
    person(browser, "Emil").click()
    wait_until_still(browser)
    expect(labels.first).to_be_hidden()
    expect(browser.locator("#network .generation-line").first).to_be_hidden()


def test_an_ended_marriage_is_not_drawn_as_a_couple(browser, service):  # noqa: F811
    uid = samples.create(
        service, {}, [("Ada", "spouse", "Bo"), ("Ada", "parent", "Cy"), ("Bo", "parent", "Cy")], []
    )
    browser.goto("/network")
    wait_until_still(browser)
    expect(browser.locator("#network .line.tree")).to_have_count(1)
    expect(browser.locator("#network .line.pair")).to_have_count(1)
    service.set_relationship(uid["Ada"], "spouse", uid["Bo"], "Test", "2010", "2015")
    browser.goto("/network")
    wait_until_still(browser)
    expect(browser.locator("#network .line.pair")).to_have_count(0)
    expect(browser.locator("#network .line.tree")).to_have_count(1)
    expect(browser.locator("#network .line.thread.g2")).to_have_count(1)


# --- Hiding lines ---

ME = "Ada Me"


@pytest.fixture
def circle_of_friends(service):
    """The owner and two friends who know each other, a colleague from before and a child of the owner."""
    uid = {n: service.create({"first_name": n}, "Test") for n in ("Ada", "Bo", "Cy", "Dee", "Kit")}
    service.set_me(uid["Ada"])
    for a, kind, b, *period in (
        ("Bo", "friend", "Ada"),
        ("Cy", "friend", "Ada"),
        ("Bo", "friend", "Cy"),
        ("Dee", "colleague", "Bo", "2018", "2019"),
        ("Ada", "parent", "Kit"),
    ):
        service.set_relationship(uid[a], kind, uid[b], "Test", *period)
    return uid


def drawn(page):
    """What is drawn between the people: the shape of every line."""
    wait_until_still(page)
    return sorted(
        page.locator("#network .background .line").evaluate_all("l => l.map(e => e.getAttribute('d'))")
    )


def places(page):
    return page.locator("#network .node").evaluate_all("l => l.map(e => e.getAttribute('transform'))")


def chip(page, name):
    return page.locator("#network-filter").get_by_role("button", name=name, exact=True)


def test_everything_is_shown_until_it_is_switched_off(browser, circle_of_friends):  # noqa: F811
    browser.goto("/network")
    before, where = drawn(browser), places(browser)
    for name in ("Family", "Friendship", "Work", "Lines to me", "Ended"):
        expect(chip(browser, name)).to_have_attribute("aria-pressed", "true")
    expect(chip(browser, "Love")).to_have_count(0)  # there is nothing of that kind
    chip(browser, "Friendship").click()
    expect(browser.locator("#network .background .line.g1")).to_have_count(0)
    expect(browser.locator("#network .background .line.g0")).not_to_have_count(0)
    assert places(browser) == where  # nobody moves
    expect(browser.locator("#network .node.dimmed")).to_have_count(0)
    chip(browser, "Friendship").click()
    assert drawn(browser) == before


@pytest.mark.parametrize("name, left", [("Lines to me", 2), ("Ended", 4), ("Family", 4), ("Work", 4)])
def test_each_switch_hides_its_lines(browser, circle_of_friends, name, left):  # noqa: F811
    browser.goto("/network")
    assert len(drawn(browser)) == 5
    where = places(browser)
    chip(browser, name).click()
    expect(chip(browser, name)).to_have_attribute("aria-pressed", "false")
    expect(browser.locator("#network .background .line")).to_have_count(left)
    assert places(browser) == where


def test_a_hidden_tie_is_not_named_when_pointing_at_someone(browser, circle_of_friends):  # noqa: F811
    browser.goto("/network")
    wait_until_still(browser)
    chip(browser, "Friendship").click()
    person(browser, "Bo").focus()
    browser.keyboard.press("Shift")  # focus from the keyboard points like a mouse
    person(browser, "Bo").hover()
    expect(browser.locator("#network .spokes path")).to_have_count(1)  # the colleague from before
    assert roles(browser) == ["Colleague"]


def test_without_an_owner_and_ended_ties_there_is_nothing_to_switch_off(browser, family):  # noqa: F811
    browser.goto("/network")
    expect(chip(browser, "Work")).to_have_count(1)
    expect(chip(browser, "Lines to me")).to_have_count(0)
    expect(chip(browser, "Ended")).to_have_count(0)


def test_what_is_hidden_stays_hidden_after_a_new_relationship(browser, service, circle_of_friends):  # noqa: F811
    uid = circle_of_friends
    browser.goto(f"/network?person={uid['Cy']}&with={uid['Dee']}")
    browser.locator("#network-all").wait_for()
    browser.goto("/network")
    wait_until_still(browser)
    chip(browser, "Work").click()
    person(browser, "Cy").click()
    browser.locator("#network-content .add-relationship summary").click()
    choose_person(browser.locator("#network-content"), "Dee")
    browser.locator("#network-content .add-relationship select[name=kind]").select_option("friend")
    browser.locator("#network-content .add-relationship .button").click()
    browser.locator("#network-all").click()
    expect(chip(browser, "Work")).to_have_attribute("aria-pressed", "false")
    expect(browser.locator("#network .background .line.g3")).to_have_count(0)


# --- Until the drawing is there ---


def loading(page):
    return page.locator("#network-loading")


def hold_back(page, pattern="**/static/network.js"):
    """Keeps a script waiting. Returns a list that gets the held request, `resume()` lets it go."""
    held = []
    page.route(pattern, held.append)
    return held


@pytest.mark.parametrize("query", ["", "?person={Emil}", "?person={Emil}&with={Tom}"])
def test_a_spinner_is_there_until_the_drawing_is(browser, family, query):  # noqa: F811
    held = hold_back(browser)
    browser.goto("/network" + query.format(**family), wait_until="commit")
    expect(loading(browser)).to_be_visible()
    expect(loading(browser)).to_contain_text("Drawing the network")
    expect(loading(browser)).to_have_attribute("role", "status")
    expect(browser.locator("#network-filter")).to_be_hidden()  # nothing to operate yet
    # Turned by CSS, so it goes on while the layout keeps the browser busy.
    assert loading(browser).locator(".spinner").evaluate(
        "e => e.getAnimations().map(a => Object.keys(a.effect.getKeyframes()[0]).includes('transform'))"
    ) == [True]
    held[0].continue_()
    wait_until_still(browser)
    expect(loading(browser)).to_be_hidden()


def test_the_browser_can_paint_the_spinner_before_the_layout_starts(browser, family):  # noqa: F811
    # DOMContentLoaded comes right after the module has run up to its first pause.
    browser.add_init_script(
        "addEventListener('DOMContentLoaded', () => "
        "(window.drawnTooEarly = document.querySelectorAll('#network .node').length))"
    )
    browser.goto("/network")
    wait_until_still(browser)
    assert browser.evaluate("window.drawnTooEarly") == 0


def test_with_reduced_motion_the_spinner_stands_still(browser, family):  # noqa: F811
    browser.emulate_media(reduced_motion="reduce")
    held = hold_back(browser)
    browser.goto("/network", wait_until="commit")
    expect(loading(browser)).to_contain_text("Drawing the network")
    assert loading(browser).locator(".spinner").evaluate("e => e.getAnimations().length") == 0
    held[0].continue_()
    wait_until_still(browser)


@pytest.mark.parametrize(
    "script, body",
    [
        ("network.js", None),
        ("network-layout.js", None),
        ("network-lines.js", "export nonsense("),
        ("network-worker.js", None),
        ("network-worker.js", "onmessage = () => { throw new Error('nonsense'); };"),
    ],
)
def test_a_failed_script_gives_the_list_instead_of_an_endless_spinner(browser, family, script, body):  # noqa: F811
    browser.allowed_errors = (
        "Failed to load resource",
        "SyntaxError",
        "Unexpected",
        "nonsense",
        "be arranged",
    )
    browser.context.route(
        f"**/static/{script}",
        lambda route: (
            route.abort() if body is None else route.fulfill(body=body, content_type="text/javascript")
        ),
    )
    browser.goto("/network")
    expect(browser.get_by_text("The network couldn’t be drawn.")).to_be_visible()
    expect(browser.locator("#network-list")).to_be_visible()
    expect(loading(browser)).to_be_hidden()


def test_with_nothing_to_draw_there_is_no_spinner(browser, service):  # noqa: F811
    browser.goto("/network")
    expect(browser.locator(".empty-state")).to_be_visible()
    expect(loading(browser)).to_have_count(0)


def test_without_any_kind_the_additions_rest_and_one_click_shows_all(browser, circle_of_friends):  # noqa: F811
    browser.goto("/network")
    before = drawn(browser)
    extras = [chip(browser, "Lines to me"), chip(browser, "Ended")]
    show_all = chip(browser, "Show all")
    expect(show_all).to_be_hidden()
    extras[0].click()
    for name in ("Family", "Friendship"):
        chip(browser, name).click()
    for extra in extras:
        expect(extra).to_be_enabled()
    expect(show_all).to_be_hidden()
    chip(browser, "Work").click()
    for extra in extras:
        expect(extra).to_be_disabled()
    # What was chosen is kept for when a kind comes back.
    expect(extras[0]).to_have_attribute("aria-pressed", "false")
    expect(extras[1]).to_have_attribute("aria-pressed", "true")
    chip(browser, "Family").click()
    expect(extras[0]).to_be_enabled()
    expect(extras[0]).to_have_attribute("aria-pressed", "false")
    chip(browser, "Family").click()
    show_all.click()
    expect(show_all).to_be_hidden()
    expect(chip(browser, "Family")).to_be_focused()
    for name in ("Family", "Friendship", "Work", "Lines to me", "Ended"):
        expect(chip(browser, name)).to_have_attribute("aria-pressed", "true")
        expect(chip(browser, name)).to_be_enabled()
    assert drawn(browser) == before


# --- Room between families ---


def two_families():
    """Two families of three generations that know each other well, so that they are drawn close."""
    edges = []
    for f in ("A", "B"):
        edges += [(f"{f}Gran", "spouse", f"{f}Grandpa"), (f"{f}Gran", "parent", f"{f}Mum")]
        edges += [(f"{f}Grandpa", "parent", f"{f}Mum"), (f"{f}Mum", "spouse", f"{f}Dad")]
        for child in ("Kim", "Lou"):
            edges += [(f"{f}Mum", "parent", f"{f}{child}"), (f"{f}Dad", "parent", f"{f}{child}")]
    return [*edges, ("AKim", "friend", "BKim"), ("AMum", "friend", "BMum"), ("ADad", "colleague", "BDad")]


def room_between(result):
    """For every two family trees: how far apart they are sideways and in height."""
    boxes = []
    for group in result["groups"]:
        if rows := group["rows"]:
            left = group["label"]["x"] - group["label"]["width"] if group["label"] else group["left"]
            boxes.append((left, group["right"], rows[0]["y"], rows[-1]["y"]))
    return [(max(b[0] - a[1], a[0] - b[1]), max(b[2] - a[3], a[2] - b[3])) for a, b in combinations(boxes, 2)]


@pytest.mark.parametrize("tall", [False, True])
@pytest.mark.parametrize("owner", [None, "AKim"])
def test_families_stand_well_apart(arrange, tall, owner):
    edges = two_families()
    result = arrange(edges, tall=tall, owner=owner)
    ((sideways, height),) = room_between(result)
    assert sideways >= 390 or height >= 310, (sideways, height)


def test_families_that_stood_close_before_move_apart(arrange):
    edges = two_families()
    position = arrange(edges)["position"]
    close = {name: [x, y] for name, (x, y) in position.items()}
    for name in close:
        if name.startswith("B"):
            close[name] = [position["A" + name[1:]][0] + 450, position["A" + name[1:]][1] + 78]
    ((sideways, height),) = room_between(arrange(edges, previous=close))
    assert sideways >= 390 or height >= 310, (sideways, height)


# --- Switches that don't fit beside the search ---


def toggle(page):
    return page.locator("#network-filter-toggle")


def switches(page):
    return page.locator("#network-switches")


def one_row(page):
    """Whether what is at the top of the network stands in one row."""
    tops = page.locator("#network-search, #network-filter-toggle, #network-switches button").evaluate_all(
        "l => l.filter(e => e.checkVisibility()).map(e => Math.round(e.getBoundingClientRect().top))"
    )
    return max(tops) - min(tops) < 4


def test_switches_that_fit_stand_beside_the_search(browser, circle_of_friends):  # noqa: F811
    browser.set_viewport_size({"width": 1600, "height": 900})
    browser.goto("/network")
    wait_until_still(browser)
    expect(toggle(browser)).to_be_hidden()
    expect(chip(browser, "Family")).to_be_visible()
    assert one_row(browser)


@pytest.mark.parametrize("width", [700, 390])
def test_switches_without_room_are_behind_a_button(browser, circle_of_friends, width):  # noqa: F811
    browser.set_viewport_size({"width": width, "height": 800})
    browser.goto("/network")
    wait_until_still(browser)
    expect(toggle(browser)).to_have_attribute("aria-expanded", "false")
    expect(switches(browser)).to_be_hidden()
    assert one_row(browser)
    toggle(browser).click()
    expect(toggle(browser)).to_have_attribute("aria-expanded", "true")
    chip(browser, "Family").click()
    chip(browser, "Work").click()
    expect(switches(browser)).to_be_visible()  # stays open for the next one
    expect(toggle(browser)).to_have_accessible_name("Filter 2 hidden")
    box = switches(browser).bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width
    chip(browser, "Friendship").click()
    chip(browser, "Show all").click()
    expect(toggle(browser)).to_have_accessible_name("Filter")
    browser.keyboard.press("Escape")
    expect(switches(browser)).to_be_hidden()
    expect(toggle(browser)).to_be_focused()


def test_the_switches_close_on_a_click_beside_them_or_leaving_with_the_keyboard(browser, circle_of_friends):  # noqa: F811
    browser.set_viewport_size({"width": 700, "height": 800})
    browser.goto("/network")
    wait_until_still(browser)
    toggle(browser).click()
    browser.mouse.click(350, 650)
    expect(switches(browser)).to_be_hidden()
    toggle(browser).focus()
    browser.keyboard.press("Enter")
    browser.keyboard.press("Tab")
    expect(chip(browser, "Family")).to_be_focused()
    for _ in range(5):
        browser.keyboard.press("Tab")
    expect(switches(browser)).to_be_hidden()


def test_the_switches_move_behind_the_button_when_the_window_gets_narrow(browser, circle_of_friends):  # noqa: F811
    browser.set_viewport_size({"width": 1600, "height": 900})
    browser.goto("/network")
    wait_until_still(browser)
    browser.set_viewport_size({"width": 950, "height": 900})
    expect(toggle(browser)).to_be_visible()
    browser.set_viewport_size({"width": 1600, "height": 900})
    expect(toggle(browser)).to_be_hidden()
    expect(chip(browser, "Family")).to_be_visible()


# --- The card of a person ---


def card(page):
    return page.locator("#network-card")


def point_at(page, name):
    """A mouse that moves onto a person, which is what brings the card."""
    box = person(page, name).locator(".disc").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x - 4, y - 4)
    page.mouse.move(x, y)


def boxes_apart(a, b):
    return (
        a["x"] + a["width"] <= b["x"]
        or b["x"] + b["width"] <= a["x"]
        or a["y"] + a["height"] <= b["y"]
        or b["y"] + b["height"] <= a["y"]
    )


@pytest.fixture
def friend_in_a_circle(service, circle_of_friends):
    service.update(circle_of_friends["Bo"], {"last_name": "Berg", "circles": ["Choir"]}, None, "Test")
    return circle_of_friends


def test_pointing_at_someone_shows_their_card(browser, friend_in_a_circle):  # noqa: F811
    browser.goto("/network")
    wait_until_still(browser)
    expect(card(browser)).to_be_hidden()
    point_at(browser, "Bo")
    expect(card(browser)).to_be_visible()
    for part in ("Bo Berg", "Friend", "Choir", "BB"):
        expect(card(browser)).to_contain_text(part)
    assert boxes_apart(card(browser).bounding_box(), person(browser, "Bo").bounding_box())
    expect(browser.locator("#network .node title")).to_have_count(0)  # no second tooltip
    point_at(browser, "Dee")
    expect(card(browser)).to_contain_text("Dee")
    expect(card(browser)).not_to_contain_text("Colleague")  # not tied to me
    browser.mouse.move(5, 400)
    expect(card(browser)).to_be_hidden()


def test_the_card_comes_with_keyboard_focus_and_stays_in_the_picture(browser, friend_in_a_circle):  # noqa: F811
    browser.set_viewport_size({"width": 390, "height": 700})
    browser.goto("/network")
    wait_until_still(browser)
    stage = browser.locator("#stage").bounding_box()
    browser.locator('#network .node[tabindex="0"]').focus()
    for key in ("ArrowUp", "ArrowLeft", "ArrowDown", "ArrowRight"):
        browser.keyboard.press(key)
        wait_until_still(browser)
        focused = browser.locator("#network .node:focus")
        expect(card(browser)).to_be_visible()
        expect(focused).to_have_attribute("aria-describedby", "network-card")
        box = card(browser).bounding_box()
        assert box["x"] >= stage["x"] and box["x"] + box["width"] <= stage["x"] + stage["width"]
        assert box["y"] >= stage["y"] and box["y"] + box["height"] <= stage["y"] + stage["height"]
        assert boxes_apart(box, focused.bounding_box())
    browser.keyboard.press("Escape")
    expect(card(browser)).to_be_hidden()


def test_tapping_shows_no_card(new_page, server, friend_in_a_circle):
    page = new_page(viewport={"width": 390, "height": 700}, base_url=server, has_touch=True, is_mobile=True)
    page.goto("/login")
    page.goto("/network")
    wait_until_still(page)
    person(page, "Bo").tap()
    page.locator("#network-content h1").wait_for()
    wait_until_still(page)
    expect(card(page)).to_be_hidden()


@pytest.mark.parametrize("width", [1000, 390])
def test_the_card_keeps_clear_of_the_person_view(browser, friend_in_a_circle, width):  # noqa: F811
    browser.set_viewport_size({"width": width, "height": 700})
    browser.goto(f"/network?person={friend_in_a_circle['Ada']}")
    wait_until_still(browser)
    panel = browser.locator("#network-person").bounding_box()
    nodes = browser.locator("#network .node:not(.gone, .bead)")
    for n in range(nodes.count()):
        nodes.nth(n).evaluate("e => { e.blur(); e.focus({ focusVisible: true }); }")
        if card(browser).is_visible():
            assert boxes_apart(card(browser).bounding_box(), panel)
    expect(card(browser)).to_be_visible()


# --- Speed ---


def test_a_real_address_book_is_arranged_within_the_time_limit(arrange):
    names, edges = samples.busy(40)
    assert 60 <= len(edges) <= 100
    result = arrange(edges, names, owner=names[0])
    assert result["duration"] < 8000 * samples.PATIENCE


def computed(page):
    """ "computed" or "remembered": where the picture on the screen comes from."""
    wait_until_still(page)
    return page.locator("#stage").get_attribute("data-layout")


def test_the_picture_is_computed_once_and_kept(browser, circle_of_friends):  # noqa: F811
    browser.goto("/network")
    assert computed(browser) == "computed"
    first = (places(browser), drawn(browser))
    browser.reload()
    assert computed(browser) == "remembered"
    assert (places(browser), drawn(browser)) == first


def test_a_new_relationship_or_a_new_version_computes_it_again(browser, service, store, circle_of_friends):  # noqa: F811
    browser.goto("/network")
    assert computed(browser) == "computed"
    service.set_relationship(circle_of_friends["Dee"], "friend", circle_of_friends["Kit"], "Test")
    browser.reload()
    assert computed(browser) == "computed"
    # What an older version of the app has drawn does not count, neither here nor on the server.
    store.set_picture("wide", '{"key":"old","layout":{"positions":[]}}')
    browser.evaluate(
        "const k = JSON.parse(document.getElementById('network-data').textContent);"
        "const s = JSON.parse(localStorage.getItem('drawn-wide'));"
        "localStorage.setItem('drawn-wide', JSON.stringify({ ...s, key: 'old' }))"
    )
    browser.reload()
    assert computed(browser) == "computed"


def test_a_damaged_memory_does_no_harm(browser, store, circle_of_friends):  # noqa: F811
    browser.goto("/network")
    wait_until_still(browser)
    for _ in range(100):  # it is uploaded beside the page
        if store.picture("wide"):
            break
        browser.wait_for_timeout(100)
    browser.evaluate("localStorage.setItem('drawn-wide', '{')")
    browser.reload()
    assert computed(browser) == "remembered"  # from the server
    assert len(drawn(browser)) == 5


def test_what_is_kept_has_no_names_and_goes_with_the_account(browser, circle_of_friends):  # noqa: F811
    browser.goto("/network")
    wait_until_still(browser)
    kept = browser.evaluate("localStorage.getItem('drawn-wide')")
    assert kept and not any(name in kept for name in ("Ada", "Dee", "Kit"))
    browser.evaluate("localStorage.setItem('account', 'somebody else')")
    browser.goto("/people")
    assert browser.evaluate("localStorage.getItem('drawn-wide')") is None


# --- Leaving while the network is being drawn ---


@pytest.fixture
def endless(browser):  # noqa: F811
    """Arranging that never finishes, as if the address book were huge."""
    browser.context.route(
        "**/static/network-worker.js",
        lambda route: route.fulfill(
            body="onmessage = () => { for (;;) {} };", content_type="text/javascript"
        ),
    )


def still_drawing(page):
    with page.expect_event("worker"):
        page.goto("/network")
    expect(loading(page)).to_be_visible()
    expect(page.locator("#stage.ready")).to_have_count(0)


def test_a_link_works_at_once_while_the_network_is_drawn(browser, family, endless):  # noqa: F811
    still_drawing(browser)
    browser.get_by_role("link", name="Calendar").click(timeout=5000)
    browser.wait_for_url("**/calendar", timeout=5000)
    assert browser.workers == []  # the computation is abandoned


def test_the_back_button_works_at_once_while_the_network_is_drawn(browser, family, endless):  # noqa: F811
    browser.goto("/people")
    still_drawing(browser)
    browser.go_back(timeout=5000)
    browser.wait_for_url("**/people", timeout=5000)


def test_the_person_view_can_be_used_while_the_network_is_drawn(browser, family, endless):  # noqa: F811
    with browser.expect_event("worker"):
        browser.goto(f"/network?person={family['Emil']}")
    browser.locator("#network-content [data-person]").first.click(timeout=5000)
    browser.wait_for_url("**/contacts/**", timeout=5000)


# --- Computed ahead, while another page is open ---


def wait_for_ahead(page):
    """Until the picture for the data of this page has been computed ahead."""
    for _ in range(100):
        if page.evaluate("localStorage.getItem('ahead') === document.body.dataset.network"):
            return
        page.wait_for_timeout(200)
    raise AssertionError("no picture was computed")


def test_another_page_computes_the_picture_ahead(browser, circle_of_friends):  # noqa: F811
    browser.goto("/people")
    wait_for_ahead(browser)
    browser.goto("/network")
    assert computed(browser) == "remembered"
    assert len(drawn(browser)) == 5


def test_after_a_change_it_is_computed_ahead_again(browser, service, circle_of_friends):  # noqa: F811
    browser.goto("/people")
    wait_for_ahead(browser)
    service.set_relationship(circle_of_friends["Dee"], "friend", circle_of_friends["Kit"], "Test")
    browser.reload()
    wait_for_ahead(browser)
    browser.goto("/network")
    assert computed(browser) == "remembered"


def test_a_small_screen_computes_nothing_ahead(browser, circle_of_friends):  # noqa: F811
    browser.set_viewport_size({"width": 390, "height": 800})
    browser.goto("/people")
    browser.wait_for_timeout(2500)
    assert browser.evaluate("[localStorage.getItem('drawn-narrow'), localStorage.getItem('drawn-wide')]") == [
        None,
        None,
    ]
