"""When you last had contact with someone, calculated from the moments."""

import io
import json
import zipfile
from datetime import date, timedelta

import pytest
from helpers import app_today
from test_mcp import call_tools

from peoplebase.web import last_contact_line

ACTOR = "Test"


@pytest.fixture
def people(service):
    return {n: service.create({"first_name": n}, ACTOR) for n in ("Anna", "Ben", "Cem", "Dora")}


def ago(days):
    return (app_today() - timedelta(days=days)).isoformat()


def moment(service, uid, when, **details):
    service.set_entry(uid, "moment", {"date": when, **details}, ACTOR)


def last(service, uid):
    return service.contact(uid)["last_contact"]


def names(contacts):
    return [k["first_name"] for k in contacts]


def test_it_is_the_latest_moment_of_any_type(service, people):
    a = people["Anna"]
    assert last(service, a) is None
    moment(service, a, ago(30), title="Barbecue")
    moment(service, a, ago(12), value="call")
    moment(service, a, ago(20), title="Picnic")
    assert last(service, a) == {"date": ago(12), "type": "call", "title": ""}


def test_moments_in_the_future_do_not_count(service, people):
    a = people["Anna"]
    moment(service, a, ago(-1))
    moment(service, a, str(app_today().year + 1))
    assert last(service, a) is None
    moment(service, a, app_today().isoformat()[:7], title="This month")
    assert last(service, a)["title"] == "This month"


def test_it_follows_changes_for_everyone_in_the_moment(service, people):
    a, b, c, _ = people.values()
    moment(service, a, ago(5), title="Barbecue", people=[b])
    assert [last(service, x) and last(service, x)["title"] for x in (a, b, c)] == ["Barbecue"] * 2 + [None]
    number = service.contact(a)["entries"]["moment"][0]["id"]
    service.set_entry(b, "moment", {"date": ago(3), "title": "Picnic", "people": [a, c]}, ACTOR, number)
    assert [last(service, x)["date"] for x in (a, b, c)] == [ago(3)] * 3
    service.remove_entry(c, number, ACTOR)
    assert [last(service, x) for x in (a, b, c)] == [None] * 3
    service.restore(service.history(a)[0]["id"], ACTOR)
    assert [last(service, x)["title"] for x in (a, b, c)] == ["Picnic"] * 3


def test_the_owner_has_none(service, people):
    moment(service, people["Anna"], ago(1))
    service.set_me(people["Anna"])
    assert last(service, people["Anna"]) is None


def test_longest_without_contact_first(service, people):
    a, b, c, _ = people.values()
    moment(service, a, ago(10))
    moment(service, b, str(app_today().year - 2))
    moment(service, c, ago(100))
    assert names(service.contacts(by="last_contact")) == ["Ben", "Cem", "Anna", "Dora"]
    service.update(b, {"deceased": True}, None, ACTOR)
    service.set_me(c)
    assert names(service.contacts(by="last_contact")) == ["Anna", "Dora"]
    assert names(service.contacts("dor", by="last_contact")) == ["Dora"]
    assert len(service.contacts()) == 4


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        ("2026-12-21", "Last contact today, Board games"),
        ("2026-12-20", "Last contact yesterday, Board games"),
        ("2026-12-09", "Last contact 12 days ago, Board games"),
        ("2026-07", "Last contact in July 2026, Board games"),
        ("2014", "Last contact in 2014, Board games"),
    ],
)
def test_the_line_stays_as_imprecise_as_the_date(when, expected):
    contact = {"date": when, "type": "meetup", "title": "Board games"}
    assert last_contact_line(contact, date(2026, 12, 21)) == expected


def test_without_a_title_the_line_names_the_type(language):
    contact = {"date": "2026-12-09", "type": "call", "title": ""}
    assert last_contact_line(contact, date(2026, 12, 21)) == "Last contact 12 days ago, Called"


def test_not_in_the_export(service, people):
    moment(service, people["Anna"], ago(1))
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        data = json.loads(z.read("contacts.json"))
    assert all("last_contact" not in k for k in data["contacts"])


def test_on_the_page_and_in_the_list(me, service, people):
    a, b, _, _ = people.values()
    moment(service, a, ago(40), title="Barbecue")
    moment(service, b, ago(12), title="Board games")
    service.update(a, {"circles": ["Friends"]}, None, ACTOR)
    assert "Last contact 12 days ago, Board games" in me.get(f"/contacts/{b}").text
    assert "Last contact" not in me.get(f"/contacts/{people['Cem']}").text

    page = me.get("/people?sort=last_contact").text
    order = [page.index(f"<strong>{n}<") for n in ("Anna", "Ben", "Cem", "Dora")]
    assert order == sorted(order)
    assert f'href="/contacts/{a}?sort=last_contact"' in page
    assert '<input type="hidden" name="sort" value="last_contact">' in page
    narrowed = me.get("/people?sort=last_contact&circle=Friends&search=ann").text
    assert "<strong>Anna<" in narrowed and "<strong>Ben<" not in narrowed
    assert 'href="/people?circle=Friends&amp;search=ann"' in narrowed  # back to "by name"


def test_over_mcp(server, store, service, people):
    moment(service, people["Anna"], ago(4), title="Barbecue")
    found, one = call_tools(
        server,
        store.create_key("AI", "api"),
        ("search_contacts", {"sort": "last_contact"}),
        ("get_contact", {"uid": people["Anna"]}),
    )
    assert one["last_contact"] == {"date": ago(4), "type": "meetup", "title": "Barbecue"}
    assert [k["first_name"] for k in found] == ["Anna", "Ben", "Cem", "Dora"]
