"""Finding contacts that are probably the same person, and the hints about them."""

import pytest
from helpers import read_form, vcard
from test_mcp import call_tools, key  # noqa: F401

from peoplebase.duplicates import number

ACTOR = "Test"


def person(service, first="", last="", phone="", email="", label="Mobile", **more):
    fields = {"first_name": first, "last_name": last, **more}
    fields |= {"phones": [{"value": phone, "label": label}]} if phone else {}
    fields |= {"emails": [{"value": email}]} if email else {}
    return service.create(fields, ACTOR)


def found(service):
    return [(p["reasons"], {k["name"] for k in p["contacts"]}) for p in service.duplicates()]


@pytest.mark.parametrize(
    "text",
    ["+49 171 2345678", "0049 171/234 56 78", "0171-2345678", "+49 (0) 171 2345678", "+49 0171 2345678"],
)
def test_notations_of_a_number(text):
    assert number(text) == "+491712345678"


@pytest.mark.parametrize("text", ["110", "", "ask Ben", "2345"])
def test_too_short_for_a_number(text):
    assert number(text) == ""


MOBILE, LANDLINE = "+49 171 2345678", "0241 5550199"


@pytest.mark.parametrize(
    "one, other, reasons",
    [
        (("Anna", "Muster"), ("anna", "MUSTER"), ["same name"]),
        (("Zoé", "Krüger"), ("Zoe", "Krueger"), ["same name"]),
        (("Anna", "Muster"), ("Muster", "Anna"), ["same name"]),
        (("Anna Muster", ""), ("Anna", "Muster"), ["same name"]),
        (("Anna", "Muster", MOBILE), ("A.", "Muster", "0171 2345678"), ["same phone number"]),
        (("Anna", "Muster", MOBILE), ("Anna", "Muster", MOBILE), ["same name", "same phone number"]),
        (("Anna", "Muster", MOBILE), ("Anna", "Brandt", MOBILE), ["same phone number"]),
        (("Anna", "Muster", LANDLINE), ("Anna", "", LANDLINE), ["same phone number"]),
        (("Anna", "Muster", "", "A@example.org"), ("Anna", "", "", "a@Example.org"), ["same email"]),
    ],
)
def test_found(service, one, other, reasons):
    a, b = person(service, *one), person(service, *other)
    person(service, "Cem", "Sample")
    (pair,) = service.duplicates()
    assert pair["reasons"] == reasons and {k["uid"] for k in pair["contacts"]} == {a, b}


@pytest.mark.parametrize(
    "one, other",
    [
        (("Anna", "Muster"), ("Ben", "Muster")),
        (("Anna", "Muster"), ("A.", "Muster")),
        (("Anna", "Muster"), ("Anna", "")),
        (("Anna", "Muster", LANDLINE), ("Ben", "Muster", LANDLINE)),
        (("Anna", "Muster", LANDLINE), ("", "Muster", LANDLINE)),
        (("Anna", "Muster", LANDLINE), ("Anna", "Brandt", LANDLINE)),
        (("Anna", "Muster", MOBILE), ("Ben", "Muster", MOBILE)),
        (("Anna", "Muster", "", "home@example.org"), ("Ben", "Muster", "", "home@example.org")),
        (("Anna", "Muster", "110"), ("Anna", "Brandt", "110")),
    ],
)
def test_not_found(service, one, other):
    """People who live together share a lot. A few good hits are better than many."""
    person(service, *one), person(service, *other)
    assert service.duplicates() == []


def test_nickname_and_companies(service):
    person(service, "Anneliese", "Muster", nickname="Anna")
    person(service, "Anna", "Muster", company="Fnord")
    person(service, company="Fnord", phone=MOBILE)
    person(service, "Cem", "Sample", MOBILE)
    assert found(service) == [(["same name"], {"Anneliese Muster", "Anna Muster"})]


def test_the_same_address_means_nothing(service):
    home = [{"street": "Sample Road 1", "city": "Aachen"}]
    person(service, "Anna", "Muster", addresses=home), person(service, "Ben", "Muster", addresses=home)
    assert service.duplicates() == []


def test_different_birthdays_are_different_people_unless_more_fits(service):
    """Parents and children can have the same name."""
    person(service, "Karl", "Muster", MOBILE, birthday="1950-01-01")
    younger = person(service, "Karl", "Muster", birthday="1980-01-01")
    assert service.duplicates() == []
    service.update(younger, {"phones": [{"value": MOBILE}]}, None, ACTOR)
    assert len(service.duplicates()) == 1


def test_whoever_has_a_relationship_is_never_suggested(service):
    a, b = person(service, "Karl", "Muster"), person(service, "Karl", "Muster")
    service.set_relationship(a, "parent", b, ACTOR)
    assert service.duplicates() == []


def test_not_the_same_person_is_remembered_and_can_be_undone(service):
    a, b = person(service, "Karl", "Muster"), person(service, "Karl", "Muster")
    number = service.set_distinct(b, a, ACTOR)
    assert service.duplicates() == []
    assert service.history()[0]["text"] == "Not the same person: Karl Muster and Karl Muster"
    assert service.set_distinct(a, b, ACTOR) is None
    service.restore(number, ACTOR)
    assert len(service.duplicates()) == 1


# --- Hints in the browser ---


def test_hints_lead_to_the_comparison(me, service, pc):
    a = person(service, "Anna", "Muster", MOBILE)
    assert "Maybe the same" not in me.get(f"/contacts/{a}").text
    assert "duplicate" not in me.get("/people").text
    pc.put("b.vcf", vcard("b/1", "Anna", "Muster"), new=True)
    page = me.get(f"/contacts/{a}").text
    assert "Maybe the same as" in page and f'href="/contacts/{a}/merge/~Yi8x"' in page
    for path in ("/people", "/people?view=to-complete"):
        assert 'href="/duplicates"' in me.get(path).text
    assert 'href="/duplicates"' not in me.get("/people?search=anna").text
    page = me.get("/duplicates").text
    assert "Same name" in page and "/merge/" in page
    response = me.post(f"/contacts/{a}/distinct/~Yi8x")
    assert response.url.path == f"/contacts/{a}" and "Maybe the same" not in response.text
    assert "No duplicates" in me.get("/duplicates").text


def test_creating_the_same_again_asks_first_and_loses_nothing(me, service):
    a = person(service, "Anna", "Muster", MOBILE)
    entered = {"first_name": "Anna", "last_name": "Brandt", "phone_value": "01712345678", "note": "Tea"}
    response = me.post("/new", data=entered)
    assert response.status_code == 409 and len(service.contacts()) == 1
    assert "same phone number" in response.text and f'href="/contacts/{a}"' in response.text
    form = read_form(response.text)
    assert form["note"] == ["Tea"] and form["phone_value"] == ["01712345678"]
    # Whoever else turns up after a change in the form is mentioned too.
    person(service, "Cem", "Sample")
    again = me.post("/new", data=form | {"first_name": "Cem", "last_name": "Sample", "phone_value": ""})
    assert again.status_code == 409 and "Cem Sample" in again.text
    response = me.post("/new", data=form)
    assert response.status_code == 200 and "Contact added." in response.text
    assert len(service.contacts()) == 3 and service.duplicates() == []


def test_creating_over_mcp_needs_to_be_certain(server, key, service):  # noqa: F811
    a = person(service, "Anna", "Muster")
    fields = {"first_name": "Anna", "last_name": "Muster"}
    refused, accepted = call_tools(
        server,
        key,
        ("create_contact", {"fields": fields}),
        ("create_contact", {"fields": fields, "someone_else": True}),
    )
    assert refused.startswith("ERROR") and "Anna Muster" in refused and a in refused
    assert accepted["name"] == "Anna Muster" and len(service.contacts()) == 2
    assert service.duplicates() == []


def test_finding_over_mcp(server, key, service):  # noqa: F811
    a = person(service, "Anna", "Muster", job="Pilot")
    b = person(service, "Anna", "Muster", job="Carpenter")
    (pairs,) = call_tools(server, key, ("find_duplicates", {}))
    (pair,) = pairs
    assert pair["reasons"] == ["same name"] and pair["keep_uid"] == a and pair["other_uid"] == b
    assert pair["differences"] == {"job": ["Pilot", "Carpenter"]}
    call_tools(server, key, ("not_the_same_person", {"uid": a, "other_uid": b}))
    assert service.duplicates() == []
