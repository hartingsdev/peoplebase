"""A link from a contact to the photos of that person in a photo library."""

import html
import re

import pytest
from helpers import read_form
from test_mcp import call_tools

from peoplebase.vcard import InvalidInput

LINK = "https://photos.example.org/people/42"


@pytest.fixture
def anna(service):
    return service.create({"first_name": "Anna", "last_name": "Muster"}, "Browser")


def button(page: str) -> str | None:
    """Where the button "Photos" next to Call and Email leads."""
    found = re.search(r'<a class="photos" href="([^"]*)" target="_blank" rel="noreferrer">', page)
    return found and html.unescape(found[1])


def test_the_link_is_set_in_the_form_and_opens_from_the_page(me, service, anna):
    assert button(me.get(f"/contacts/{anna}").text) is None
    form = read_form(me.get(f"/contacts/{anna}/edit").text)
    assert me.post(f"/contacts/{anna}/edit", data=form | {"photos_link": f" {LINK} "}).status_code == 200
    assert service.contact(anna)["photos_link"] == LINK
    assert button(me.get(f"/contacts/{anna}").text) == LINK


@pytest.mark.parametrize("link", ["javascript:alert(1)", "photos.example.org/people/42", "https://a b"])
def test_only_web_addresses_are_taken(me, service, anna, link):
    with pytest.raises(InvalidInput, match="https://"):
        service.update(anna, {"photos_link": link}, None, "Browser")
    form = read_form(me.get(f"/contacts/{anna}/edit").text)
    response = me.post(f"/contacts/{anna}/edit", data=form | {"photos_link": link})
    assert response.status_code == 400 and service.contact(anna)["photos_link"] == ""


def test_it_stays_in_peoplebase(service, dav, anna):
    service.update(anna, {"photos_link": LINK}, None, "Browser")
    card = dav.cards()[anna][2]
    assert "Muster" in card and "photos.example.org" not in card


def test_it_is_in_the_history_and_can_be_undone(service, anna):
    service.update(anna, {"photos_link": LINK}, None, "Browser")
    line = service.history(anna, changes=True)[0]
    assert "Link to photos" in line["text"] and LINK in str(line["changes"])
    service.restore(line["id"], "Browser")
    assert service.contact(anna)["photos_link"] == ""


def test_merging_keeps_it(service, anna):
    other = service.create({"first_name": "Anna", "photos_link": LINK}, "Browser")
    service.merge(anna, other, {}, "Browser")
    assert service.contact(anna)["photos_link"] == LINK


def test_an_ai_can_set_and_read_it(server, store, pc):
    key = store.create_key("Assistant", "api")
    results = call_tools(
        server,
        key,
        ("create_contact", {"fields": {"first_name": "Anna", "photos_link": LINK}}),
        lambda e: ("get_contact", {"uid": e[0]["uid"]}),
    )
    assert results[1]["photos_link"] == LINK


# --- The library, named once in the settings --------------------------------


def settings(me, name, url):
    return me.post("/settings/photos", data={"name": name, "url": url})


def test_the_library_is_named_in_the_settings(me, service, anna):
    assert settings(me, "Family pictures", "https://photos.example.org").status_code == 200
    page = me.get("/settings").text
    assert 'value="Family pictures"' in page and 'value="https://photos.example.org"' in page
    form = me.get(f"/contacts/{anna}/edit").text
    assert "Family pictures" in form and 'href="https://photos.example.org"' in form
    # Without a link of their own and without a pattern there is nothing to open for a person.
    assert button(me.get(f"/contacts/{anna}").text) is None


def test_a_library_that_searches_by_name_needs_no_link_per_person(me, service, anna):
    settings(me, "", "https://photos.example.org/search?q={name}")
    assert button(me.get(f"/contacts/{anna}").text) == "https://photos.example.org/search?q=Anna%20Muster"
    service.update(anna, {"photos_link": LINK}, None, "Browser")
    assert button(me.get(f"/contacts/{anna}").text) == LINK


def test_an_address_for_the_library_has_to_be_a_web_address(me, store):
    response = settings(me, "Pictures", "javascript:alert(1)")
    assert response.status_code == 400 and "https://" in response.text
    assert store.photo_library == ("", "")


def test_the_library_can_be_removed_again(me, store):
    settings(me, "Pictures", "https://photos.example.org")
    settings(me, "", "")
    assert store.photo_library == ("", "")
