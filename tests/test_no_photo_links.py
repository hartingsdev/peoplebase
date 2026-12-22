"""Photos of a person elsewhere are a link like any other: the contact has no field of its own for them,
and the settings know no photo library (issue #33, taken back)."""

import pytest
from test_mcp import call_tools

LINK = "https://photos.example.org/people/42"


@pytest.fixture
def anna(service):
    return service.create({"first_name": "Anna", "last_name": "Muster"}, "Browser")


def test_there_is_no_field_no_button_and_no_setting(me, service, anna):
    assert "photos_link" not in me.get(f"/contacts/{anna}/edit").text
    assert 'class="photos"' not in me.get(f"/contacts/{anna}").text
    assert 'id="photos"' not in me.get("/settings").text
    assert me.post("/settings/photos", data={"url": LINK}).status_code == 404
    assert "photos_link" not in service.contact(anna)


def test_the_field_is_unknown(service, anna):
    with pytest.raises(KeyError):
        service.update(anna, {"photos_link": LINK}, None, "Browser")


def test_an_ai_is_not_offered_it(server, store, pc):
    key = store.create_key("Assistant", "api")
    results = call_tools(
        server, key, ("create_contact", {"fields": {"first_name": "Anna"}}), lambda e: ("get_contact", e[0])
    )
    assert "photos_link" not in str(results)
