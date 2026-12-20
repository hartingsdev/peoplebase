import io
import json
import zipfile
from datetime import date

import pytest
from helpers import ADDRESS_BOOK, field, vcard

from peoplebase.dav import Conflict
from peoplebase.service import ContactService, NotFound
from peoplebase.vcard import InvalidInput

ACTOR = "Test"


@pytest.fixture
def anna(service):
    return service.create({"first_name": "Anna", "last_name": "Muster", "birthday": "1990-05-06"}, ACTOR)


@pytest.fixture
def ben(service):
    return service.create({"first_name": "Ben", "last_name": "Muster"}, ACTOR)


def relationships_of(v, uid):
    return [(b["name"], b["label"]) for b in v.contact(uid)["relationships"]]


def test_created_contact_arrives_on_the_device_and_vice_versa(service, anna, pc):
    (text,) = pc.contacts().values()
    assert field(text, "UID") == anna
    pc.put("b2.vcf", vcard("b2", "Berta", "Sample"), new=True)
    assert service.contact("b2")["name"] == "Berta Sample"


def test_list_is_sorted_by_name_and_searchable(service, anna, ben):
    service.create(
        {"first_name": "Änne", "last_name": "Zett", "phones": [{"value": "+49 (0) 241-55"}]}, ACTOR
    )
    assert [k["name"] for k in service.contacts()] == ["Anna Muster", "Änne Zett", "Ben Muster"]
    assert [k["name"] for k in service.contacts("muster")] == ["Anna Muster", "Ben Muster"]
    assert [k["name"] for k in service.contacts("muster ben")] == ["Ben Muster"]
    assert [k["name"] for k in service.contacts("024155")] == ["Änne Zett"]
    assert [k["name"] for k in service.contacts("anne")] == ["Änne Zett"]


def test_search_also_finds_how_met_and_note(service, anna, ben):
    service.update(anna, {"how_met": "Choir in Aachen"}, None, ACTOR)
    assert [k["uid"] for k in service.contacts("choir")] == [anna]


def test_updating_through_the_app(service, anna, pc):
    version = service.contact(anna)["version"]
    new = {
        "phones": [{"value": "1", "label": "Mobile"}],
        "note": "likes tea",
        "gender": "f",
        "deceased": True,
    }
    k = service.update(anna, new, version, ACTOR)
    assert (k["note"], k["gender"], k["deceased"]) == ("likes tea", "f", True)
    assert field(*pc.contacts().values(), "TEL") == "1"
    assert k["version"] != version


def test_updating_with_an_old_version_is_rejected(service, anna, pc):
    version = service.contact(anna)["version"]
    ((path, text),) = pc.contacts().items()
    name = path.removeprefix(ADDRESS_BOOK)
    pc.put(name, text.replace("Muster", "Meier"), etag=pc.etag(name))
    with pytest.raises(Conflict):
        service.update(anna, {"note": "x"}, version, ACTOR)
    assert service.contact(anna)["note"] == ""

    version = service.contact(anna)["version"]
    service.update(anna, {"note": "first"}, version, ACTOR)
    with pytest.raises(Conflict):
        service.update(anna, {"note": "second"}, version, ACTOR)


def test_unchanged_saving_leaves_no_history(service, anna):
    k = service.contact(anna)
    before = len(service.history())
    service.update(anna, {"first_name": "Anna", "note": ""}, k["version"], ACTOR)
    assert len(service.history()) == before


def test_invalid_gender(service, anna):
    with pytest.raises(InvalidInput):
        service.update(anna, {"gender": "w"}, None, ACTOR)


def test_unknown_contact(service):
    with pytest.raises(NotFound):
        service.contact("missing")


# --- Relationships ---


def test_relationship_is_right_from_both_sides(service, anna, ben):
    service.set_relationship(ben, "child", anna, ACTOR)  # Ben is the child of Anna
    assert relationships_of(service, anna) == [("Ben Muster", "Child")]
    assert relationships_of(service, ben) == [("Anna Muster", "Parent")]


def test_label_depends_on_the_gender(service, anna, ben):
    service.update(anna, {"gender": "f"}, None, ACTOR)
    service.update(ben, {"gender": "m"}, None, ACTOR)
    service.set_relationship(anna, "aunt_uncle", ben, ACTOR)
    assert relationships_of(service, ben) == [("Anna Muster", "Aunt")]
    assert relationships_of(service, anna) == [("Ben Muster", "Nephew")]


def test_same_relationship_exists_only_once(service, anna, ben):
    service.set_relationship(ben, "child", anna, ACTOR)
    service.set_relationship(anna, "parent", ben, ACTOR)
    service.set_relationship(anna, "friend", ben, ACTOR)
    service.set_relationship(ben, "friend", anna, ACTOR)
    assert len(relationships_of(service, anna)) == 2


def test_relationship_with_oneself_of_unknown_kind_or_with_unknown_person(service, anna, ben):
    with pytest.raises(InvalidInput):
        service.set_relationship(anna, "friend", anna, ACTOR)
    with pytest.raises(InvalidInput):
        service.set_relationship(anna, "nonsense", ben, ACTOR)
    with pytest.raises(NotFound):
        service.set_relationship(anna, "friend", "missing", ACTOR)


def test_removing_a_relationship(service, anna, ben):
    service.set_relationship(ben, "child", anna, ACTOR)
    service.remove_relationship(service.contact(ben)["relationships"][0]["id"], ACTOR)
    assert relationships_of(service, anna) == relationships_of(service, ben) == []


# --- History ---


def test_deleted_contact_comes_back_with_everything(service, anna, ben, pc):
    service.update(anna, {"note": "likes tea"}, None, ACTOR)
    service.set_relationship(ben, "child", anna, ACTOR)
    service.delete(anna, ACTOR)
    assert relationships_of(service, ben) == [] and len(pc.events()) == 0
    service.restore(service.history(anna)[0]["id"], ACTOR)
    assert service.contact(anna)["note"] == "likes tea"
    assert relationships_of(service, ben) == [("Anna Muster", "Parent")]
    assert len(pc.events()) == 1


def test_every_kind_of_change_can_be_undone(service, anna, ben):
    def latest(uid):
        return service.history(uid)[0]["id"]

    service.update(anna, {"last_name": "New"}, None, ACTOR)
    service.restore(latest(anna), ACTOR)
    assert service.contact(anna)["name"] == "Anna Muster"

    service.update(anna, {"note": "x"}, None, ACTOR)
    service.restore(latest(anna), ACTOR)
    assert service.contact(anna)["note"] == ""

    service.set_relationship(ben, "child", anna, ACTOR)
    service.restore(latest(anna), ACTOR)
    assert relationships_of(service, anna) == []
    service.restore(latest(ben), ACTOR)  # undoing can be undone too
    assert relationships_of(service, anna) == [("Ben Muster", "Child")]


def test_history_is_readable(service, anna, ben):
    service.update(anna, {"last_name": "New", "how_met": "x"}, None, ACTOR)
    service.set_relationship(ben, "child", anna, ACTOR)
    texts = [e["text"] for e in service.history(anna)]
    assert texts == [
        "Relationship added: Anna New is the parent of Ben Muster",
        "Changed: How you met",
        "Changed: Last name",
        "Contact added",
    ]


# --- Birthdays and export ---


def test_upcoming_birthdays(service, anna):
    service.create({"first_name": "Cem", "birthday": "--01-02"}, ACTOR)
    service.create({"first_name": "Dora", "birthday": "2000-02-29"}, ACTOR)
    v = service.upcoming_birthdays(today=date(2026, 12, 20), days=80)
    assert [(g["name"], g["date"], g["turns"], g["in_days"]) for g in v] == [
        ("Cem", "2027-01-02", None, 13),
        ("Dora", "2027-02-28", 27, 70),
    ]


def test_deceased_people_are_not_among_the_upcoming_birthdays(service, anna):
    service.update(anna, {"deceased": True}, None, ACTOR)
    assert service.upcoming_birthdays(today=date(2026, 5, 1), days=30) == []


def test_export_contains_everything(service, anna, ben):
    service.update(anna, {"how_met": "Choir", "gender": "f"}, None, ACTOR)
    service.set_relationship(ben, "child", anna, ACTOR)
    with zipfile.ZipFile(io.BytesIO(service.export())) as z:
        assert set(z.namelist()) == {"contacts.vcf", "contacts.json"}
        assert z.read("contacts.vcf").decode().count("BEGIN:VCARD") == 2
        data = json.loads(z.read("contacts.json"))
    assert {k["name"] for k in data["contacts"]} == {"Anna Muster", "Ben Muster"}
    assert next(k for k in data["contacts"] if k["uid"] == anna)["how_met"] == "Choir"
    assert data["relationships"] == [{"person": anna, "is": "parent", "of": ben, "since": "", "until": ""}]


def test_restart_keeps_relationships(tmp_path, service, anna, ben):
    from peoplebase.dav import Dav
    from peoplebase.store import Store

    service.set_relationship(ben, "child", anna, ACTOR)
    store = Store(tmp_path)
    assert relationships_of(ContactService(Dav(tmp_path, store), store), anna) == [("Ben Muster", "Child")]


def test_special_letters_are_sorted_by_their_base_letter(service):
    for name in ("Zoe", "Łukasz", "Lea", "Ørjan", "Max"):
        service.create({"first_name": name}, ACTOR)
    assert [k["name"] for k in service.contacts()] == ["Lea", "Łukasz", "Max", "Ørjan", "Zoe"]
    assert [k["name"] for k in service.contacts("lukasz")] == ["Łukasz"]


def test_mutual_relationship_reads_right_in_the_history(service, anna, ben):
    service.set_relationship(anna, "friend", ben, ACTOR)
    text = service.history(anna)[0]["text"]
    assert text.startswith("Relationship added: ") and text.endswith(" (friends)") and " and " in text


def test_no_longer_deceased_has_no_date_of_death(service):
    uid = service.create({"first_name": "Anna", "death_date": "2020"}, "Test")
    k = service.update(uid, {"deceased": False}, None, "Test")
    assert (k["deceased"], k["death_date"]) == (False, "")
