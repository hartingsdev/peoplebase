"""The data that the views Today, People and Network need."""

import re
import sqlite3

import pytest
from helpers import ADDRESS_BOOK, field, read_form, vcard
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase.store import Store
from peoplebase.vcard import apply, as_dict, parse
from peoplebase.web import website_url

ACTOR = "Test"


def add_person(v, first_name, **more):
    return v.create({"first_name": first_name, **more}, ACTOR)


# --- Circles ---


def test_circles_are_categories_in_the_vcard(pc, service):
    pc.put(
        "a1.vcf",
        vcard("a1", "Anna", "Muster", "CATEGORIES:Family,Choir\\, Aachen", "CATEGORIES:Neighbours"),
        new=True,
    )
    assert service.contact("a1")["circles"] == ["Family", "Choir, Aachen", "Neighbours"]
    service.update("a1", {"circles": ["Choir, Aachen", "Friends"]}, None, ACTOR)
    assert field(pc.get(ADDRESS_BOOK + "a1.vcf").text, "CATEGORIES") == "Choir\\, Aachen,Friends"
    service.update("a1", {"circles": []}, None, ACTOR)
    assert field(pc.get(ADDRESS_BOOK + "a1.vcf").text, "CATEGORIES") is None


def test_circles_without_duplicates_and_empty_ones():
    card = apply(None, {"uid": "a", "first_name": "A", "circles": ["Choir", " Choir ", "", "Work"]})
    assert as_dict(parse(card))["circles"] == ["Choir", "Work"]


def test_list_of_circles_counts_and_starts_with_the_common_ones(service):
    add_person(service, "A", circles=["Choir", "Friends"])
    add_person(service, "B", circles=["Choir"])
    assert service.circles() == [("Family", 0), ("Friends", 1), ("Work", 0), ("Choir", 2)]


def test_circles_in_the_form(me, service):
    uid = add_person(service, "Anna", circles=["Choir"])
    f = read_form(me.get(f"/contacts/{uid}/edit").text)
    assert f["circles"] == ["Choir"]
    me.post(f"/contacts/{uid}/edit", data=f | {"circles": ["Choir", "Family"], "new_circle": "Neighbours"})
    assert service.contact(uid)["circles"] == ["Choir", "Family", "Neighbours"]


# --- To complete ---


def names(v):
    return [k["name"] for k in v.contacts_to_complete()]


def test_to_complete_are_those_without_how_met_and_relationship(service, pc):
    anna = add_person(service, "Anna", how_met="Choir")
    add_person(service, "Old", deceased=True)
    ben = add_person(service, "Ben")
    pc.put("l1.vcf", vcard("l1", "Lena", "New"), new=True)
    assert names(service) == ["Lena New", "Ben"]  # the newest first
    assert service.contacts_to_complete()[0]["by"] == "eM Client"
    assert service.contacts_to_complete()[0]["since"]
    service.set_relationship(ben, "child", anna, ACTOR)
    assert names(service) == ["Lena New"]
    service.update("l1", {"skipped": True}, None, ACTOR)
    assert names(service) == []


def test_new_people_are_offered_to_enrich_or_skip(me, service):
    """Two buttons and no text field: the details go where all the others are."""
    lena = add_person(service, "Lena")
    page = me.get("/").text
    question = page[page.index('class="question"') :]
    question = question[: question.index("</form>")]
    assert f'<a class="button" data-person href="/contacts/{lena}" aria-label="Enrich: Lena">' in question
    assert 'name="skip" value="yes" aria-label="Skip: Lena"' in question
    assert "<input name=" not in question


def test_skipping_on_the_start_page(me, service):
    add_person(service, "Lena")
    tom = add_person(service, "Tom")
    version = service.contact(tom)["version"]
    page = me.post(f"/contacts/{tom}/complete", data={"version": version, "skip": "yes"})
    assert page.url.path == "/" and "You won’t be asked about Tom again." in page.text
    assert names(service) == ["Lena"]


def test_completing_only_skips(me, service):
    """How you met is written on the person, not sent from the start page."""
    lena = add_person(service, "Lena")
    version = service.contact(lena)["version"]
    me.post(f"/contacts/{lena}/complete", data={"version": version, "how_met": "Yoga"})
    assert service.contact(lena)["how_met"] == "" and names(service) == ["Lena"]


def test_older_database_gets_the_new_column(tmp_path):
    db = sqlite3.connect(tmp_path / "peoplebase.sqlite")
    db.execute(
        "CREATE TABLE extras (uid TEXT PRIMARY KEY, how_met TEXT NOT NULL DEFAULT '',"
        " note TEXT NOT NULL DEFAULT '', gender TEXT NOT NULL DEFAULT '', deceased INTEGER NOT NULL DEFAULT 0)"
    )
    db.execute("INSERT INTO extras (uid, how_met) VALUES ('a', 'Choir')")
    db.commit()
    db.close()
    store = Store(tmp_path)
    Store(tmp_path)
    assert store.extras()["a"]["how_met"] == "Choir" and store.extras()["a"]["skipped"] is False
    store.set_extras("a", store.extras()["a"] | {"skipped": True}, ACTOR)
    assert store.extras()["a"]["skipped"] is True


def test_old_history_entry_without_a_new_column_can_be_undone(service, store):
    uid = add_person(service, "Anna", how_met="new")
    store.record(ACTOR, "extras", uid, '{"gender": "f", "how_met": "old", "deceased": false}', "{}")
    service.restore(store.history(uid)[0]["id"], ACTOR)
    assert service.contact(uid)["how_met"] == "old"


# --- Network ---


def test_network_contains_connected_people_and_both_labels(service):
    anna = add_person(service, "Anna", gender="f")
    ben = add_person(service, "Ben", gender="m")
    alone = add_person(service, "Alone")
    service.set_relationship(ben, "child", anna, ACTOR)
    network = service.network()
    assert {p["uid"] for p in network["people"]} == {anna, ben}
    labels = {"a_is": "Mother", "b_is": "Son", "period": "", "ended": False}
    assert network["edges"] == [{"a": anna, "b": ben, "kind": "parent", **labels}]
    assert [p["uid"] for p in network["alone"]] == [alone]


def test_network_without_deleted_people(service):
    anna, ben = add_person(service, "Anna"), add_person(service, "Ben")
    service.set_relationship(ben, "child", anna, ACTOR)
    service.delete(ben, ACTOR)
    assert service.network()["edges"] == [] and service.network()["people"] == []


def test_network_page_escapes_names(me, service):
    anna, ben = add_person(service, "</script><script>alert(1)"), add_person(service, "Ben")
    service.set_relationship(ben, "friend", anna, ACTOR)
    assert "<script>alert(1)" not in me.get("/network").text


# --- The contact page: values are used there, changed in the form ---


@pytest.fixture
def anna(service):
    phones = [{"value": "1", "label": "Mobile"}, {"value": "2", "label": "Boat"}]
    return add_person(service, "Anna", phones=phones, emails=[{"value": "a@example.org"}])


def test_every_number_and_address_can_be_used(me, service, anna):
    service.update(anna, {"emails": [{"value": "a@example.org"}, {"value": "b@example.org"}]}, None, ACTOR)
    page = me.get(f"/contacts/{anna}").text
    for target in ("tel:1", "tel:2", "mailto:a@example.org", "mailto:b@example.org"):
        assert f'class="value" href="{target}"' in page


@pytest.mark.parametrize(
    "value, target",
    [
        ("https://a.example/x", "https://a.example/x"),
        ("www.a.example", "https://www.a.example"),
        ("a.example/blog?x=1", "https://a.example/blog?x=1"),
        ("@anna", None),
        ("anna at home", None),
        ("a@example.org", None),
        ("javascript:alert(1)", None),
        ("2.5", None),
    ],
)
def test_a_website_opens_also_without_https(value, target):
    assert website_url(value) == target


def test_an_address_opens_the_chosen_map_or_asks_which(me, service, anna):
    service.update(anna, {"addresses": [{"street": "Beispielweg 4", "city": "Aachen"}]}, None, ACTOR)
    service.set_map_service("openstreetmap")
    page = me.get(f"/contacts/{anna}").text
    assert re.search(r'class="value" href="https://www.openstreetmap.org/search\?query=Beispielweg', page)
    service.set_map_service("ask")
    values = me.get(f"/contacts/{anna}").text.split('<dl class="data">')[1].split("</dl>")[0]
    for host in ("openstreetmap.org", "google.com", "maps.apple.com"):
        assert host in values


def test_nothing_on_the_contact_page_changes_a_value_by_clicking(me, service, anna):
    details = {"how_met": "Choir", "note": "Likes tea", "food": "Vegan", "birthday": "1990-05-06"}
    service.update(anna, details, None, ACTOR)
    page = me.get(f"/contacts/{anna}").text
    assert all(text in page for text in ("Choir", "Likes tea", "Vegan"))
    assert "data-field" not in page and f"{anna}/edit#" not in page
    assert me.post(f"/contacts/{anna}/field", data={"field": "note", "value": "x"}).status_code == 404


def test_empty_rows_and_sections_are_not_shown(me, service):
    uid = add_person(service, "Lena")
    page = me.get(f"/contacts/{uid}").text
    assert '<dl class="data">' not in page and 'id="notes"' not in page
    # Where you met is the one thing to ask about a new contact, so the way into the form stays.
    assert f"{uid}/edit#how-met" in page


def test_no_button_to_the_network_next_to_the_tab(me, service, anna):
    ben = add_person(service, "Ben")
    service.set_relationship(ben, "friend", anna, ACTOR)
    assert "to-network" not in me.get(f"/contacts/{anna}").text


def test_every_list_has_its_own_way_to_add(me, service, anna):
    service.set_entry(anna, "gift", {"title": "Book"}, ACTOR)
    page = me.get(f"/contacts/{anna}").text
    gifts = page.split("<h2>Gift ideas</h2>")[1].split("</section>")[0]
    assert 'class="entry-form"' in gifts and 'value="gift"' in gifts
    # Below, only what has no list yet.
    below = page.split('<section class="add">')[1].split("</section>")[0]
    assert 'value="pet"' in below and 'value="gift"' not in below and "edit#" not in below


# --- Pages ---


def test_views_and_fragments(me, service, anna):
    service.update(anna, {"circles": ["Choir"]}, None, ACTOR)
    add_person(service, "Ben")
    assert ">Ben<" not in me.get("/people", params={"circle": "Choir"}).text
    assert "Anna" in me.get("/people", params={"circle": "Choir"}).text
    assert "Anna" in me.get("/").text and "Ben" in me.get("/people").text
    full = me.get(f"/contacts/{anna}").text
    part = me.get(f"/contacts/{anna}", headers={"X-Fragment": "person"}).text
    assert "<html" in full and "<html" not in part and "Anna" in part


def test_someone_to_complete_is_skipped_in_the_list_not_on_their_page(me, service):
    tom = service.create({"first_name": "Tom"}, "Test")
    service.create({"first_name": "Ida"}, "Test")
    assert 'name="skip"' not in me.get(f"/contacts/{tom}").text
    page = me.get("/people?view=to-complete").text
    assert page.count('name="skip"') == 2 and 'aria-label="Skip: Tom"' in page
    response = me.post(
        f"/contacts/{tom}/complete",
        data={"version": service.contact(tom)["version"], "skip": "yes", "back": "/people?view=to-complete"},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/people?view=to-complete"
    assert [k["name"] for k in service.contacts_to_complete()] == ["Ida"]


@pytest.mark.parametrize("back", ["https://example.org/", "//example.org/", "people"])
def test_skipping_leads_only_back_into_the_app(me, service, back):
    tom = service.create({"first_name": "Tom"}, "Test")
    version = service.contact(tom)["version"]
    response = me.post(f"/contacts/{tom}/complete", data={"version": version, "skip": "yes", "back": back})
    assert response.url.path == "/"


def test_completed_contacts_leave_the_list_without_reloading(browser, service):  # noqa: F811
    service.create({"first_name": "Ben"}, "Test")
    tom = service.create({"first_name": "Tom"}, "Test")
    browser.goto("/people?view=to-complete")
    rows = browser.locator("#results .list-item")
    count = browser.locator('.sidebar a[href="/people?view=to-complete"] b')
    expect(rows).to_have_count(2)
    expect(count).to_have_text("2")
    rows.filter(has_text="Tom").click()
    browser.evaluate("window.notReloaded = true")
    person = browser.locator("#person")
    person.locator(".add-relationship summary").click()
    person.get_by_label("Person").select_option(label="Ben")
    person.get_by_label("Type of relationship").select_option("friend")
    person.locator(".add-relationship").get_by_role("button", name="Add").click()
    # Ben is connected too once there is a relationship.
    expect(rows).to_have_count(0)
    expect(count).to_have_count(0)
    expect(person.locator("h1")).to_have_text("Tom")
    assert browser.url.split("?")[0].endswith(f"/contacts/{tom}")
    assert browser.evaluate("window.notReloaded")
