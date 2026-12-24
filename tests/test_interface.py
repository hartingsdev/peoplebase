"""What the interface shows and how it behaves in the browser."""

import pytest
from helpers import app_today, choose_person
from playwright.sync_api import expect

from peoplebase.web import grouped_relationships, initial_letter, initials, kind_groups


@pytest.mark.parametrize(
    "name, letter",
    [("Änne", "A"), ("émile", "E"), ("Łukasz", "L"), ("3M", "#"), ("“The Workshop”", "#"), ("", "#")],
)
def test_index_letter(name, letter):
    assert initial_letter(name) == letter


def test_initials():
    assert initials({"first_name": "Änne", "last_name": "Muster", "name": "Änne Muster"}) == "ÄM"
    assert initials({"first_name": "", "last_name": "", "name": "Sample Utilities"}) == "S"


def test_every_relationship_has_exactly_one_place_in_selection_and_display():
    from peoplebase.relationships import KINDS

    selection = [kind for _, kinds in kind_groups() for kind, _ in kinds]
    assert sorted(selection) == sorted(KINDS)
    shown = grouped_relationships([{"uid": "x", "kind": a} for a in KINDS], {"x": {"name": "X"}})
    assert sorted(p["kind"] for _, group in shown for p in group) == sorted(KINDS)


def shown(*relationships, couples=()):
    """`grouped_relationships` for (name, kind) pairs, each name a person of their own."""
    people = {name: {"name": name} for name, _ in relationships}
    found = grouped_relationships(
        [{"uid": name, "kind": kind, "ended": False} for name, kind in relationships], people, couples
    )
    return [(group, [p["name"] for p in members]) for group, members in found]


def test_family_is_ordered_by_closeness():
    kinds = ("cousin", "grandparent", "child", "aunt_uncle", "spouse", "sibling", "parent", "godchild")
    ((name, group),) = grouped_relationships([{"uid": "x", "kind": a} for a in kinds], {"x": {"name": "X"}})
    assert name == "Family"
    assert [p["kind"] for p in group] == [
        *("parent", "sibling", "spouse", "child", "grandparent", "aunt_uncle", "cousin", "godchild")
    ]


def test_engaged_sits_with_spouse_and_partner():
    family = dict(kind_groups())["Family"]
    kinds = [kind for kind, _ in family]
    assert kinds.index("spouse") < kinds.index("engaged") < kinds.index("partner")


def test_people_of_the_same_kind_are_ordered_by_name():
    assert shown(("Émile", "sibling"), ("Zoe", "sibling"), ("anna", "sibling")) == [
        ("Family", ["anna", "Émile", "Zoe"])
    ]


def test_couples_stand_together():
    grandparents = [("Zelda", "grandparent"), ("Bruno", "grandparent"), ("Carla", "grandparent")]
    grandparents.append(("Albert", "grandparent"))
    couples = {frozenset(("Zelda", "Albert")), frozenset(("Bruno", "Carla"))}
    assert shown(*grandparents, couples=couples) == [("Family", ["Albert", "Zelda", "Bruno", "Carla"])]


def test_a_couple_of_different_kinds_stands_together():
    # Anna's husband is a step-parent: he follows her, before the other parent and the siblings.
    people = [("Zeno", "parent"), ("Bert", "step_parent"), ("Anna", "parent"), ("Ida", "sibling")]
    couples = {frozenset(("Anna", "Bert"))}
    assert shown(*people, couples=couples) == [("Family", ["Anna", "Bert", "Zeno", "Ida"])]


def test_whoever_is_over_stays_last_even_in_a_couple():
    people = {n: {"name": n} for n in ("Anna", "Bert", "Ida")}
    relationships = [
        {"uid": "Bert", "kind": "step_parent", "ended": True},
        {"uid": "Ida", "kind": "sibling", "ended": False},
        {"uid": "Anna", "kind": "parent", "ended": False},
    ]
    ((_, group),) = grouped_relationships(relationships, people, {frozenset(("Anna", "Bert"))})
    assert [p["name"] for p in group] == ["Anna", "Ida", "Bert"]


def test_notice_appears_exactly_once(me):
    response = me.post("/new", data={"first_name": "Ben"})
    assert "Contact added." in response.text
    # The history says "Contact added" without a full stop, the notice has one.
    assert "Contact added." not in me.get(response.url.path).text


def test_history_only_links_existing_contacts(me, service):
    here, gone = (service.create({"first_name": n}, "Test") for n in ("Here", "Gone"))
    service.delete(gone, "Test")
    page = me.get("/history").text
    assert "Today" in page and f'href="/contacts/{here}"' in page
    assert f'href="/contacts/{gone}"' not in page


@pytest.fixture
def browser(chromium, server):
    """A signed-in browser. Every error message of the page makes the test fail."""
    context = chromium.new_context(viewport={"width": 1280, "height": 850}, base_url=server)
    page = context.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("/login")
    page.allowed_errors = ()
    yield page
    context.close()
    assert [f for f in errors if not any(e in f for e in page.allowed_errors)] == []


@pytest.fixture
def anna(service):
    phones = [{"value": "+49 111", "label": "Mobile"}]
    return service.create({"first_name": "Anna", "how_met": "Choir", "phones": phones}, "Test")


def test_search_while_typing_in_both_views(browser, service, anna):
    service.create({"first_name": "Ben"}, "Test")
    for path in ("/", "/people"):
        browser.goto(path)
        browser.keyboard.press("/")
        browser.keyboard.type("cho")
        expect(browser.locator("#results a")).to_have_count(1)
        assert "Anna" in browser.locator("#results").inner_text()
    browser.keyboard.press("Enter")
    browser.wait_for_url(f"**/contacts/{anna}*")
    assert browser.locator("#person h1").inner_text() == "Anna"


def test_person_opens_without_a_page_change(browser, service, anna):
    ben = service.create({"first_name": "Ben"}, "Test")
    browser.goto("/people")
    browser.evaluate("window.samePage = true")
    for uid, name in ((anna, "Anna"), (ben, "Ben")):
        browser.locator(".list-item", has_text=name).click()
        browser.wait_for_url(f"**/contacts/{uid}")
        assert browser.locator("#person h1").inner_text() == name
        assert browser.locator(".list-item[aria-current]").count() == 1
    assert browser.evaluate("window.samePage")
    browser.go_back()
    browser.locator("#person h1", has_text="Anna").wait_for()


def test_clicking_a_value_opens_no_field(browser, service, anna):
    browser.goto(f"/contacts/{anna}")
    browser.locator(".how-met p", has_text="Choir").click()
    browser.locator(".data dt").first.click()
    expect(browser.locator(".how-met :is(input, textarea), .data :is(input, textarea)")).to_have_count(0)


def test_start_page_enriches_a_new_person_in_a_sheet(browser, service, anna):
    lena = service.create({"first_name": "Lena"}, "Phone")
    browser.goto("/")
    browser.locator(".question a", has_text="Enrich").click()
    browser.locator("#sheet #person h1", has_text="Lena").wait_for()
    browser.locator("#sheet summary", has_text="Add a relationship").click()
    choose_person(browser.locator("#sheet"), "Anna")
    browser.locator("#sheet select[name=kind]").select_option("friend")
    browser.locator("#sheet .add-relationship .button").click()
    browser.locator("#sheet .surroundings li", has_text="Anna").wait_for()
    assert service.contact(lena)["relationships"]
    with browser.expect_navigation():  # closing after a change shows the start page anew
        browser.locator("#sheet .close").click()
    expect(browser.locator(".question")).to_have_count(0)
    browser.keyboard.press("/")
    browser.keyboard.type("anna")
    browser.locator("#results a", has_text="Anna").click()
    browser.locator("#sheet #person h1", has_text="Anna").wait_for()
    browser.keyboard.press("Escape")
    assert not browser.locator("#sheet").is_visible()


def test_adding_and_changing_an_entry_and_errors_without_a_page_change(browser, service, anna):
    browser.goto("/")
    browser.keyboard.press("/")
    browser.keyboard.type("anna")
    browser.locator("#results a", has_text="Anna").click()
    browser.locator(".add summary", has_text="Event").click()
    expect(browser.locator(".add details[open] [name=title]")).to_be_focused()
    browser.keyboard.type("Move to Cologne")
    date = browser.locator(".add details[open] [name=date]")
    date.fill("sometime")
    browser.keyboard.press("Enter")
    browser.locator(".add .error", has_text="isn’t a date").wait_for()
    date.fill("9.2020")
    browser.keyboard.press("Enter")
    line = browser.locator("#sheet .entry-row", has_text="Move to Cologne")
    expect(line).to_contain_text("September 2020")
    line.hover()
    line.locator("summary").click()
    expect(line.locator("[name=title]")).to_be_focused()
    browser.keyboard.press("Control+A")
    browser.keyboard.type("Move to Bonn")
    browser.keyboard.press("Enter")
    expect(browser.locator("#sheet .entry-row")).to_contain_text("Move to Bonn")
    (e,) = service.contact(anna)["entries"]["event"]
    assert (e["title"], e["date"]) == ("Move to Bonn", "2020-09")
    # The response to the first attempt was an error 400, which the console reports too.
    browser.allowed_errors = ("400",)


def test_selecting_in_the_network(browser, service, anna):
    ben = service.create({"first_name": "Ben", "gender": "m"}, "Test")
    service.set_relationship(ben, "child", anna, "Test")
    browser.goto("/network")
    browser.locator(".node", has_text="Anna").click()
    browser.locator("#network-person h1", has_text="Anna").wait_for()
    expect(browser.locator(".role", has_text="Son")).to_have_count(1)
    browser.locator("#network-person a[data-person]", has_text="Ben").click()
    browser.locator("#network-person h1", has_text="Ben").wait_for()
    expect(browser.locator(".role", has_text="Parent")).to_have_count(1)
    browser.reload()
    browser.locator("#network-person h1", has_text="Ben").wait_for()


def test_special_letters_in_the_index():
    from peoplebase.web import initial_letter

    assert [initial_letter(n) for n in ("Łukasz", "Ørjan", "Änne", "ßa", "3M")] == ["L", "O", "A", "S", "#"]


def test_the_message_page_has_no_stray_padding(browser):
    browser.allowed_errors = ("404",)
    browser.goto("/contacts/missing")
    style = browser.locator("body").evaluate(
        "e => [getComputedStyle(e).padding, getComputedStyle(e).borderRadius]"
    )
    assert style == ["0px", "0px"]


def test_what_changed_unfolds_with_the_keyboard(browser, service, anna):
    service.update(anna, {"phones": [{"value": "+49 222", "label": "Mobile"}]}, None, "Test")
    browser.goto("/history")
    changes = browser.locator(".changes").first
    expect(changes.locator("dd")).to_be_hidden()
    changes.locator("summary").focus()
    browser.keyboard.press("Enter")
    expect(changes.locator("dd")).to_contain_text("+49 111")
    expect(changes.locator("dd")).to_contain_text("+49 222")


def test_the_hint_on_notes_is_behind_an_info_icon(browser, service):
    uid = service.create({"first_name": "Ben", "note": "Likes tea"}, "Test")
    browser.goto(f"/contacts/{uid}")
    info = browser.get_by_role("note", name="You’ll also see this note on your devices.")
    expect(info).to_be_visible()
    expect(browser.locator("p.notice", has_text="also see this note")).to_have_count(0)
    tip = info.evaluate("e => getComputedStyle(e, '::after').content")
    assert "also see this note" not in tip
    info.focus()
    assert "also see this note" in info.evaluate("e => getComputedStyle(e, '::after').content")


def test_only_the_list_scrolls_not_the_whole_page(browser, service):
    """A hidden "(deceased)" far down the list once stretched the page and added a second scroll bar."""
    for n in range(40):
        service.create({"first_name": f"Zed{n:02}", "deceased": n == 39}, "Test")
    browser.goto("/people")
    assert browser.evaluate("document.documentElement.scrollHeight <= innerHeight")


def come_back(page, after_seconds=60):
    """Leaves the window and comes back later, as somebody does who used their phone meanwhile."""
    page.evaluate(
        """seconds => {
            dispatchEvent(new Event("blur"));
            const now = Date.now;
            Date.now = () => now() + seconds * 1000;
            dispatchEvent(new Event("focus"));
        }""",
        after_seconds,
    )


def test_coming_back_shows_what_changed_elsewhere(browser, service, anna):
    browser.goto(f"/contacts/{anna}")
    browser.evaluate("window.samePage = true")
    service.update(anna, {"phones": [{"value": "+49 999", "label": "Mobile"}]}, None, "Phone")
    service.create({"first_name": "Carla"}, "Phone")
    come_back(browser, after_seconds=5)  # only a moment away: nothing is fetched
    browser.wait_for_timeout(300)
    expect(browser.locator(".data a.value").first).to_have_text("+49 111")

    come_back(browser)
    expect(browser.locator(".data a.value").first).to_have_text("+49 999")
    expect(browser.locator(".list-item", has_text="Carla")).to_have_count(1)
    expect(browser.locator(".list-item[aria-current] strong")).to_have_text("Anna")
    assert browser.evaluate("window.samePage")


def test_coming_back_keeps_search_and_scroll(browser, service):
    for n in range(40):
        service.create({"first_name": f"Person {n:02}"}, "Test")
    service.create({"first_name": "Other"}, "Test")
    browser.goto("/people")
    browser.locator("input[type=search]").fill("person")
    expect(browser.locator("#results .list-item")).to_have_count(40)
    browser.locator(".list-header .title > :first-child").click()
    browser.locator("#results").evaluate("e => e.scrollTop = 500")
    service.create({"first_name": "Person new"}, "Phone")
    come_back(browser)
    expect(browser.locator("#results .list-item")).to_have_count(41)
    assert browser.locator("input[type=search]").input_value() == "person"
    assert browser.locator("#results").evaluate("e => e.scrollTop") == 500


def test_coming_back_while_the_network_is_computed_ahead(browser, service, anna):
    held = []
    browser.route("**/network", held.append)  # the request made in the background gets no answer yet
    with browser.expect_request("**/network"):
        browser.goto("/people")
    service.create({"first_name": "Person new"}, "Phone")
    come_back(browser)
    expect(browser.locator("#results .list-item")).to_have_count(2)
    held[0].continue_()


def test_coming_back_during_another_request_refreshes_afterwards(browser, service, anna):
    held = []
    browser.goto("/people")
    # The search is answered as things were when it was sent, but only later.
    browser.route("**/people?search=*", lambda route: held.append((route, route.fetch())), times=1)
    browser.locator("input[type=search]").fill("a")
    while not held:
        browser.wait_for_timeout(50)
    browser.locator(".list-header .title > :first-child").click()
    service.create({"first_name": "Anton"}, "Phone")
    come_back(browser)
    route, response = held[0]
    route.fulfill(response=response)
    expect(browser.locator("#results .list-item")).to_have_count(2)


def hold(page, pattern):
    """Keeps back the next request for this address, until the test lets it go."""
    held = []
    # The rule stays: taking the last one away would let go of what is held.
    page.route(pattern, lambda route: route.continue_() if held else held.append(route))
    return held


def wait_for_held(page, held):
    while not held:
        page.wait_for_timeout(50)


def set_hidden(page, hidden):
    page.evaluate("v => Object.defineProperty(document, 'hidden', {value: v, configurable: true})", hidden)


def test_a_refresh_that_is_due_while_the_page_is_hidden_is_not_lost(browser, service, anna):
    browser.goto("/people")
    other = hold(browser, "**/calendar")
    browser.evaluate("void fetch('/calendar')")
    wait_for_held(browser, other)
    service.create({"first_name": "Anton"}, "Phone")
    come_back(browser)
    set_hidden(browser, True)
    other[0].continue_()
    browser.wait_for_timeout(600)
    set_hidden(browser, False)
    come_back(browser, after_seconds=1)
    expect(browser.locator("#results .list-item")).to_have_count(2)


def test_a_request_started_during_the_refresh_goes_first(browser, service, anna):
    browser.goto("/people")
    service.create({"first_name": "Anton"}, "Phone")
    own = hold(browser, "**/people")
    come_back(browser)
    wait_for_held(browser, own)
    other = hold(browser, "**/calendar")
    browser.evaluate("void fetch('/calendar')")
    wait_for_held(browser, other)
    own[0].continue_()
    browser.wait_for_timeout(600)
    expect(browser.locator("#results .list-item")).to_have_count(1)  # not while the other one runs
    other[0].continue_()
    expect(browser.locator("#results .list-item")).to_have_count(2)


def test_opening_somebody_during_the_refresh_keeps_it_due(browser, service, anna):
    browser.goto("/people")
    service.create({"first_name": "Anton"}, "Phone")
    own = hold(browser, "**/people")
    come_back(browser)
    wait_for_held(browser, own)
    browser.locator("#results .list-item").first.click()
    expect(browser.locator("#person")).to_be_visible()
    own[0].continue_()
    expect(browser.locator("#results .list-item")).to_have_count(2)


@pytest.mark.parametrize("unfolds", [False, True])
def test_a_sheet_opened_during_the_refresh_keeps_it_due(browser, service, anna, unfolds):
    today = app_today().strftime("--%m-%d")
    service.create({"first_name": "Berta", "birthday": today}, "Test")
    browser.goto("/")
    service.create({"first_name": "Anton", "birthday": today}, "Phone")
    own = hold(browser, "**/")
    come_back(browser)
    wait_for_held(browser, own)
    browser.locator('a[data-person][title*="Berta"]').first.click()
    expect(browser.locator("#sheet #person")).to_be_visible()
    if unfolds:  # what was folded out in there goes away with the sheet
        browser.evaluate("document.querySelector('#sheet details:not(:has(> dialog))').open = true")
    own[0].continue_()
    browser.wait_for_timeout(600)
    anton = browser.locator('a[data-person][title*="Anton"]')
    expect(anton).to_have_count(0)  # nothing changes behind the sheet
    browser.locator("#sheet .close").click()
    expect(anton.first).to_be_visible()


def test_coming_back_leaves_unfinished_work_alone(browser, service, anna):
    address = {"street": "Ring 1", "city": "Aachen", "label": "Home"}
    service.update(anna, {"addresses": [address]}, None, "Test")
    browser.goto(f"/contacts/{anna}")

    def changed_elsewhere_meanwhile(number):
        service.update(anna, {"phones": [{"value": number, "label": "Mobile"}]}, None, "Phone")
        come_back(browser)
        browser.wait_for_timeout(400)
        expect(browser.locator(".data a.value").first).to_have_text("+49 111")

    # An open menu
    browser.locator("#person .menu.map > summary").click()
    changed_elsewhere_meanwhile("+49 202")
    browser.locator("#person .menu.map > summary").click()

    # Selected text
    browser.locator("#person h1").dblclick()
    changed_elsewhere_meanwhile("+49 203")
    browser.locator("#person h1").click()

    # Something typed into a form that was folded away again
    event = browser.locator(".add details", has=browser.locator("summary", has_text="Event"))
    event.locator("summary").click()
    event.locator("[name=title]").fill("Move to Cologne")
    event.locator("summary").click()
    browser.locator("#person h1").click()
    changed_elsewhere_meanwhile("+49 204")
    expect(event.locator("[name=title]")).to_have_value("Move to Cologne")


def test_coming_back_to_somebody_deleted_elsewhere(browser, service, anna):
    browser.allowed_errors = ("404",)
    browser.goto(f"/contacts/{anna}")
    service.delete(anna, "Phone")
    come_back(browser)
    expect(browser.locator("#person")).to_have_count(0)
    expect(browser.locator("body.message-page")).to_have_count(1)


def test_only_pages_for_reading_are_fetched_again(browser, service, anna):
    requests = []
    browser.on("request", lambda r: requests.append(r.url))
    for path in (f"/contacts/{anna}/edit", "/new", "/settings", "/network"):
        browser.goto(path)
        if path == "/network":  # its scripts keep loading while it is being drawn
            browser.locator("#stage.ready").wait_for()
        requests.clear()
        come_back(browser)
        browser.wait_for_timeout(300)
        assert requests == [], path


def test_coming_back_to_the_start_page_and_the_history(browser, service, anna):
    browser.goto("/")
    service.create({"first_name": "Lena"}, "Phone")
    come_back(browser)
    expect(browser.locator(".question", has_text="Lena")).to_have_count(1)
    expect(browser.locator('.nav-item[data-tab="people"] b')).to_have_text("2")
    browser.keyboard.press("/")  # searching still works
    browser.keyboard.type("lena")
    expect(browser.locator("#results a", has_text="Lena")).to_have_count(1)

    browser.goto("/history")
    service.create({"first_name": "Mia"}, "Phone")
    come_back(browser)
    expect(browser.locator(".day").first).to_contain_text("Mia")


def test_relationship_forms_close_with_cancel_and_escape(browser, service, anna):
    ben = service.create({"first_name": "Ben"}, "Test")
    service.set_relationship(ben, "child", anna, "Test")
    browser.goto(f"/contacts/{anna}")
    row = browser.locator(".surroundings li", has_text="Ben")
    pen = row.locator("summary")
    for close in ("Cancel", "Escape"):
        row.hover()
        pen.click()
        expect(row.locator("[name=kind]")).to_be_focused()
        since = row.locator("[name=since]")
        since.fill("2014")
        if close == "Cancel":
            row.get_by_role("link", name="Cancel").click()
        else:
            browser.keyboard.press("Escape")
        expect(row.locator("details")).not_to_have_attribute("open", "")
        expect(pen).to_be_focused()
        expect(since).to_have_value("")  # what was typed is gone when it opens again

    adding = browser.locator("details.add-relationship")
    for close in ("Cancel", "Escape"):
        adding.locator("summary").click()
        adding.locator("[name=kind]").select_option("parent")
        adding.locator("[name=since]").fill("2014")
        if close == "Cancel":
            adding.get_by_role("link", name="Cancel").click()
        else:
            adding.locator("[name=since]").press("Escape")
        expect(adding).not_to_have_attribute("open", "")
        expect(adding.locator("summary")).to_be_focused()
    (b,) = service.contact(anna)["relationships"]
    assert (b["name"], b["since"]) == ("Ben", "")


def test_the_rest_of_a_long_group_opens_and_closes_below_the_list(browser, service, anna):
    for name in ("Ben", "Cleo", "David", "Emil", "Fritz", "Greta", "Hanna"):
        service.set_relationship(service.create({"first_name": name}, "Test"), "cousin", anna, "Test")
    browser.goto(f"/contacts/{anna}")
    hanna = browser.locator(".surroundings li", has_text="Hanna")
    more = browser.get_by_role("button", name="2 more")
    expect(hanna).to_be_hidden()
    more.click()
    expect(hanna).to_be_visible()
    less = browser.get_by_role("button", name="Show fewer")
    expect(less).to_have_attribute("aria-expanded", "true")
    assert less.bounding_box()["y"] > hanna.bounding_box()["y"]  # the button stays below the list
    less.click()
    expect(hanna).to_be_hidden()
    expect(browser.get_by_role("button", name="2 more")).to_be_focused()
