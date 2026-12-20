"""The entry for yourself: one contact is you. It is at the centre of the network."""

import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401
from test_network import person, wait_until_still

from peoplebase.service import NotFound

ACTOR = "Test"


@pytest.fixture
def people(service):
    uid = {
        n: service.create({"first_name": n, "last_name": "X"}, ACTOR)
        for n in ("Rob", "Ada", "Bo", "Cy", "Di")
    }
    service.set_relationship(uid["Ada"], "parent", uid["Rob"], ACTOR)
    service.set_relationship(uid["Bo"], "friend", uid["Rob"], ACTOR)
    service.set_relationship(uid["Cy"], "friend", uid["Bo"], ACTOR)
    return uid


def test_exactly_one_contact_is_me(service, people):
    assert not any(k["me"] for k in service.contacts())
    service.set_me(people["Rob"])
    service.set_me(people["Ada"])
    assert [k["first_name"] for k in service.contacts() if k["me"]] == ["Ada"]
    service.set_me(None)
    assert not any(k["me"] for k in service.contacts())
    with pytest.raises(NotFound):
        service.set_me("missing")


def test_nobody_asks_how_i_met_myself(service, people):
    assert [k["first_name"] for k in service.contacts_to_complete()] == ["Di"]
    service.set_me(people["Di"])
    assert service.contacts_to_complete() == []


def test_deleting_and_restoring_me(service, people):
    service.set_me(people["Rob"])
    service.delete(people["Rob"], ACTOR)
    assert not any(k["me"] for k in service.contacts())
    service.restore(service.history()[0]["id"], ACTOR)
    assert service.contact(people["Rob"])["me"]


def test_adding_myself(me, service):
    page = me.get("/people").text
    assert 'href="/settings#you"' in page
    assert "How do you know each other?" not in me.get("/new?me=yes").text
    me.post("/new", data={"first_name": "Rob", "me": "yes"})
    (rob,) = service.contacts()
    assert rob["me"]
    page = me.get(f"/contacts/{rob['uid']}").text
    assert "How you know each other" not in page and "Add a moment" not in page
    assert 'href="/settings#you"' not in page


def test_choosing_an_existing_contact_in_the_settings(me, service, people):
    me.post("/settings/you", data={"uid": people["Rob"]})
    assert service.contact(people["Rob"])["me"]
    me.post("/settings/you", data={"uid": ""})
    assert not service.contact(people["Rob"])["me"]
    assert me.post("/settings/you", data={"uid": "missing"}).status_code == 404


def test_i_am_on_top_and_offered_first(me, service, people):
    service.set_me(people["Rob"])
    results = me.get("/people").text.split('id="results"')[1]
    assert results.index("Rob X") < results.index("Ada X")
    page = me.get(f"/contacts/{people['Di']}").text
    options = page.split('name="person"')[1].split("</select>")[0]
    assert f'<option value="{people["Rob"]}" selected>Rob X (you)</option>' in options
    # Whoever is connected to me already needs somebody else next.
    options = me.get(f"/contacts/{people['Bo']}").text.split('name="person"')[1].split("</select>")[0]
    assert "selected" not in options
    # I am always there, so I am not offered as a companion.
    picker = page.split('class="full people-picker"')[1].split("</fieldset>")[0]
    assert "Ada X" in picker and "Rob X" not in picker


def test_people_without_anyone_else_still_see_me_in_the_network(browser, service):  # noqa: F811
    service.set_me(service.create({"first_name": "Rob"}, ACTOR))
    service.create({"first_name": "Ada"}, ACTOR)
    browser.goto("/network")
    wait_until_still(browser)
    expect(person(browser, "Rob").locator(".name")).to_have_text("You")
    expect(browser.locator("#network-alone > summary")).to_have_text("1 not connected yet")


@pytest.mark.parametrize("size", [(1440, 900), (390, 844)])
def test_i_am_at_the_centre(browser, service, people, size):  # noqa: F811
    for n in range(6):
        uid = service.create({"first_name": f"F{n}"}, ACTOR)
        service.set_relationship(uid, "friend", people["Rob"], ACTOR)
    service.set_me(people["Rob"])
    browser.set_viewport_size({"width": size[0], "height": size[1]})
    browser.goto("/network")
    wait_until_still(browser)
    disc = person(browser, "Rob").locator(".disc").bounding_box()
    stage = browser.locator("#stage").bounding_box()
    x = disc["x"] + disc["width"] / 2 - stage["x"] - stage["width"] / 2
    y = disc["y"] + disc["height"] / 2 - stage["y"] - stage["height"] / 2
    assert abs(x) < stage["width"] * 0.12 and abs(y) < stage["height"] * 0.14
    boxes = [e.bounding_box() for e in browser.locator("#network .node:not(.gone) .disc").all()]
    assert all(b["x"] >= stage["x"] and b["x"] + b["width"] <= stage["x"] + stage["width"] for b in boxes)


# --- The selected person stays when changing tabs ---


def test_the_selected_person_stays_selected(browser, people):  # noqa: F811
    tab = lambda name: browser.locator(".sidebar .primary-nav a", has_text=name)
    browser.goto("/people")
    browser.locator(".list-item", has_text="Bo").click()
    expect(browser.locator("#person")).to_have_attribute("aria-label", "Bo X")
    tab("Network").click()
    expect(browser.locator("#network-content h1")).to_have_text("Bo X")
    wait_until_still(browser)
    person(browser, "Cy").click()
    expect(browser.locator("#network-content h1")).to_have_text("Cy X")
    tab("Home").click()
    tab("People").click()
    expect(browser.locator("#detail #person")).to_have_attribute("aria-label", "Cy X")
    # The tab one is in leads back to all people.
    tab("People").click()
    expect(browser.locator("#person")).to_have_count(0)
    tab("Network").click()
    wait_until_still(browser)
    expect(browser.locator("#network-person")).to_be_hidden()


def test_closing_in_the_network_forgets_the_person(browser, people):  # noqa: F811
    browser.goto(f"/network?person={people['Bo']}")
    browser.locator("#network-all").click()
    browser.locator(".sidebar .primary-nav a", has_text="People").click()
    expect(browser.locator("#detail")).to_contain_text("Choose a person")


def test_a_deleted_person_is_forgotten(browser, people, service):  # noqa: F811
    browser.goto(f"/contacts/{people['Di']}")
    service.delete(people["Di"], ACTOR)
    browser.allowed_errors = ("404",)
    browser.goto("/")
    browser.locator(".sidebar .primary-nav a", has_text="People").click()
    expect(browser.locator(".message")).to_be_visible()
    browser.goto("/")
    browser.locator(".sidebar .primary-nav a", has_text="People").click()
    expect(browser.locator("#detail")).to_contain_text("Choose a person")


# --- Circles in the form ---


def test_adding_several_circles_while_creating(browser, service):  # noqa: F811
    browser.goto("/new")
    for name in ("Family", "Friends", "Work", "School", "Neighbours"):
        expect(browser.locator("#circles .selection label", has_text=name).first).to_be_visible()
    browser.get_by_label("First name").fill("Zed")
    browser.locator("#circles .selection label", has_text="Friends").click()
    field = browser.get_by_label("New circle")
    field.fill("Climbing")
    browser.keyboard.press("Enter")
    expect(field).to_have_value("")
    expect(field).to_be_focused()
    field.fill("family")  # exists already, so it is ticked instead of added twice
    browser.locator("#circles button", has_text="Add").click()
    field.fill("Chess")  # not confirmed, counts anyway
    browser.locator(".form-header [type=submit]").click()
    browser.locator("#person").wait_for()
    (zed,) = service.contacts()
    assert zed["circles"] == ["Family", "Friends", "Climbing", "Chess"]


def test_suggested_circles_are_only_in_the_form(service, me):
    assert "Neighbours" not in me.get("/").text


# --- Moments I was in ---


def test_i_stay_in_a_moment_that_is_saved_from_another_page(browser, service, people):  # noqa: F811
    details = {"title": "Barbecue", "people": [people["Ada"], people["Bo"]]}
    service.set_entry(people["Rob"], "moment", details, ACTOR)
    service.set_me(people["Rob"])
    browser.goto(f"/contacts/{people['Bo']}")
    browser.locator(".moments .entry-row summary").click()
    form = browser.locator(".moments .entry-row form.entry-form")
    expect(form.locator(".people-picker")).not_to_contain_text("Rob")
    form.locator("[name=title]").fill("Picnic")
    form.locator(".people-picker [type=search]").click()
    form.locator("label", has_text="Ada X").click()
    form.locator("button.button").click()
    expect(browser.locator(".moments strong.title")).to_have_text("Picnic")
    (moment,) = service.contact(people["Bo"])["entries"]["moment"]
    assert moment["with"] == ["Rob X"]


def test_my_moments_stay_visible(me, service, people):
    service.set_entry(people["Rob"], "moment", {"title": "Barbecue"}, ACTOR)
    service.set_me(people["Rob"])
    page = me.get(f"/contacts/{people['Rob']}").text
    moments = page.split('class="moments"')[1].split("</section>")[0]
    assert "Barbecue" in moments and "/entries" in moments and "Add a moment" not in moments
    assert "How you know each other" not in page


def test_after_deleting_me_people_offers_to_add_me_again(me, service, people):
    service.set_me(people["Rob"])
    assert "Add yourself" not in me.get("/people").text
    service.delete(people["Rob"], ACTOR)
    assert "Add yourself" in me.get("/people").text


def test_i_can_be_removed_from_a_moment_by_an_ai(service, people):
    service.set_entry(people["Bo"], "moment", {"people": [people["Rob"]]}, ACTOR)
    service.set_me(people["Rob"])
    (moment,) = service.contact(people["Bo"])["entries"]["moment"]
    service.set_entry(people["Bo"], "moment", {"people": []}, ACTOR, moment["id"], moment["version"])
    assert service.contact(people["Rob"])["entries"]["moment"] == []
