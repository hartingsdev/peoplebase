"""Who goes to phone and computer: the choice per contact, the rules, and what devices do about it."""

import pytest
from helpers import ADDRESS_BOOK, NS, field, vcard

from peoplebase.store import BROWSER, NO_EXTRAS

HIDDEN = "/me/hidden/"
CARD = ADDRESS_BOOK + "a1.vcf"


def add(pc, uid="a1", first_name="Anna", *lines):
    assert pc.put(f"{uid}.vcf", vcard(uid, first_name, "Muster", *lines), new=True).status_code == 201


def hide(service, uid="a1"):
    service.update(uid, {"on_devices": "never"}, None, BROWSER)


def show(service, uid="a1"):
    service.update(uid, {"on_devices": ""}, None, BROWSER)


def multiget(pc, *hrefs, book=ADDRESS_BOOK):
    body = "".join(f"<D:href>{h}</D:href>" for h in hrefs)
    return pc.http.request(
        "REPORT",
        book,
        headers={"Depth": "1"},
        content=f'<CR:addressbook-multiget xmlns:D="DAV:" xmlns:CR="{NS["CR"]}">'
        f"<D:prop><D:getetag/><CR:address-data/></D:prop>{body}</CR:addressbook-multiget>",
    )


def query(pc, path):
    return pc.http.request(
        "REPORT",
        path,
        headers={"Depth": "1"},
        content=f'<CR:addressbook-query xmlns:D="DAV:" xmlns:CR="{NS["CR"]}">'
        "<D:prop><D:getetag/><CR:address-data/></D:prop></CR:addressbook-query>",
    )


def test_a_hidden_person_is_in_no_answer_to_a_device(pc, service):
    add(pc, "a1", "Zora", "TEL:5550001")
    hide(service)
    answers = [
        pc.propfind("/", "1", "<D:resourcetype/><D:displayname/>"),
        pc.propfind("/me/", "1", "<D:resourcetype/><D:displayname/>"),
        pc.propfind(ADDRESS_BOOK, "1", "<D:getetag/><CR:address-data/>"),
        query(pc, ADDRESS_BOOK),
        query(pc, "/me/"),
        query(pc, "/"),
        multiget(pc, CARD),
        multiget(pc, HIDDEN + "a1.vcf"),
        multiget(pc, ADDRESS_BOOK + "../hidden/a1.vcf"),
        pc.get(ADDRESS_BOOK),
        pc.get("/me/"),
    ]
    for response in answers:
        assert "Zora" not in response.text and "5550001" not in response.text, response.text
    for response in answers[:3]:
        assert "hidden" not in response.text
    assert pc.contacts() == {}


@pytest.mark.parametrize(
    "request_",
    [
        lambda pc: pc.get(HIDDEN),
        lambda pc: pc.get(HIDDEN + "a1.vcf"),
        lambda pc: pc.propfind(HIDDEN, "1", "<D:getetag/>"),
        lambda pc: query(pc, HIDDEN),
        lambda pc: multiget(pc, HIDDEN + "a1.vcf", book=HIDDEN),
        lambda pc: pc.put("a1.vcf", vcard("a1", "Zora", "Muster", "TEL:1"), book=HIDDEN),
        lambda pc: pc.delete(HIDDEN + "a1.vcf"),
    ],
)
def test_access_to_the_hidden_book_is_refused(pc, service, request_):
    add(pc, "a1", "Zora", "TEL:5550001")
    hide(service)
    response = request_(pc)
    assert response.status_code in (403, 404) and "5550001" not in response.text
    assert service.contact("a1")["phones"][0]["value"] == "5550001"


def test_switching_back_and_forth_loses_nothing_and_duplicates_nothing(pc, service, store):
    add(pc, "a1", "Anna", "TEL:012", "X-CUSTOM:kept", "BDAY:1990-05-06")
    before = pc.get(CARD).text
    token, _, _ = pc.sync(ADDRESS_BOOK)
    for _ in range(2):
        hide(service)
        token, _, gone = pc.sync(ADDRESS_BOOK, token)
        assert gone == {CARD} and pc.contacts() == {}
        assert [k["uid"] for k in service.contacts()] == ["a1"]
        show(service)
        token, changed, _ = pc.sync(ADDRESS_BOOK, token)
        assert changed == {CARD}
        assert pc.get(CARD).text == before and len(pc.contacts()) == 1
    assert [e["kind"] for e in store.history("a1")].count("contact") == 1


def test_the_history_names_the_change_and_it_can_be_undone(pc, service):
    add(pc)
    hide(service)
    line = service.history("a1", changes=True)[0]
    assert line["text"] == "Changed: On your devices"
    service.restore(line["id"], BROWSER)
    assert len(pc.contacts()) == 1 and service.contact("a1")["on_devices"] == ""


def test_the_birthday_stays_in_the_calendar_unless_switched_off(pc, service):
    add(pc, "a1", "Anna", "BDAY:1990-05-06")
    hide(service)
    assert len(pc.events()) == 1
    service.update("a1", {"no_birthday_event": True}, None, BROWSER)
    assert pc.events() == {} and service.contact("a1")["birthday"] == "1990-05-06"
    show(service)
    assert len(pc.contacts()) == 1 and pc.events() == {}
    service.update("a1", {"no_birthday_event": False}, None, BROWSER)
    assert len(pc.events()) == 1


def test_a_new_contact_can_be_hidden_from_the_start(pc, service):
    token, _, _ = pc.sync(ADDRESS_BOOK)
    uid = service.create({"first_name": "Zora", "on_devices": "never"}, BROWSER)
    _, changed, gone = pc.sync(ADDRESS_BOOK, token)
    assert changed == set() and gone == set()
    assert service.contact(uid)["off_devices"] == "never"


def test_only_known_choices(service):
    from peoplebase.vcard import InvalidInput

    with pytest.raises(InvalidInput):
        service.create({"first_name": "Zora", "on_devices": "sometimes"}, BROWSER)


def test_a_change_to_a_hidden_contact_waits_as_a_conflict(pc, service, store):
    add(pc, "a1", "Anna", "TEL:012")
    etag = pc.etag("a1.vcf")
    token, _, _ = pc.sync(ADDRESS_BOOK)
    hide(service)
    sent = vcard("a1", "Anna", "Muster", "TEL:999")
    response = pc.put("a1.vcf", sent, etag=etag)
    assert response.status_code in (201, 204)
    assert pc.sync(ADDRESS_BOOK, token)[2] == {CARD} and pc.contacts() == {}
    assert service.contact("a1")["phones"][0]["value"] == "012"
    [conflict] = store.conflicts()
    assert conflict["actor"] == "eM Client" and "TEL:999" in conflict["card"]
    assert len(service.contacts()) == 1
    # It can be settled, and the contact stays off the devices.
    service.resolve_conflict("a1", conflict["id"], {"phones"}, None, BROWSER)
    assert service.contact("a1")["phones"][0]["value"] == "999" and pc.contacts() == {}


def test_sending_the_old_card_unchanged_is_no_conflict(pc, service, store):
    add(pc, "a1", "Anna", "TEL:012")
    text, etag = pc.get(CARD).text, pc.etag("a1.vcf")
    hide(service)
    assert pc.put("a1.vcf", text, etag=etag).status_code in (201, 204)
    assert store.conflicts() == [] and pc.contacts() == {}


def test_a_hidden_person_uploaded_again_is_no_second_contact(pc, service, store):
    add(pc, "a1", "Anna", "TEL:012")
    hide(service)
    token, _, _ = pc.sync(ADDRESS_BOOK)
    response = pc.put("other-name.vcf", vcard("a1", "Anna", "Muster", "TEL:999"), new=True)
    assert response.status_code in (201, 204)
    assert pc.sync(ADDRESS_BOOK, token)[2] == {ADDRESS_BOOK + "other-name.vcf"}
    assert pc.contacts() == {} and len(service.contacts()) == 1
    assert len(store.conflicts()) == 1


def test_a_deleted_hidden_contact_comes_back_hidden(pc, service):
    add(pc)
    hide(service)
    service.delete("a1", BROWSER)
    assert service.contacts() == []
    service.restore(service.history("a1")[0]["id"], BROWSER)
    assert len(service.contacts()) == 1 and pc.contacts() == {}


def test_hidden_contacts_survive_a_restart(pc, service, store, dav, tmp_path):
    from peoplebase.dav import Dav

    add(pc)
    hide(service)
    again = Dav(tmp_path, store)
    assert list(again.cards()) == ["a1"] and pc.contacts() == {}


def test_merging_with_a_hidden_contact(pc, service):
    add(pc, "a1", "Anna", "TEL:012")
    add(pc, "a2", "Anna", "TEL:013")
    hide(service, "a2")
    service.merge("a1", "a2", {}, BROWSER)
    assert service.contact("a1")["on_devices"] == "never" and pc.contacts() == {}
    assert store_extras_of(service, "a1") != NO_EXTRAS


def store_extras_of(service, uid):
    return service.store.extras()[uid]


def names(pc):
    return sorted(field(text, "FN") for text in pc.contacts().values())


# --- Rules ---


@pytest.fixture
def people(pc):
    add(pc, "a1", "Phone", "TEL:012")
    add(pc, "a2", "Mail", "EMAIL:mail@example.org")
    add(pc, "a3", "Home", "ADR:;;Main Street 1;Town;;;")
    add(pc, "a4", "Born", "BDAY:1990-05-06")
    add(pc, "a5", "Circle", "CATEGORIES:Family")
    add(pc, "a6", "Nothing")


@pytest.mark.parametrize(
    "rules, expected",
    [
        ((), {"Phone", "Mail", "Home", "Born", "Circle", "Nothing"}),
        (("phone",), {"Phone"}),
        (("phone", "email"), {"Phone", "Mail"}),
        (("address",), {"Home"}),
        (("birthday",), {"Born"}),
        (("circle",), {"Circle"}),
    ],
)
def test_one_fitting_rule_is_enough(pc, service, people, rules, expected):
    service.set_device_rules(rules)
    assert names(pc) == sorted(f"{n} Muster" for n in expected)
    assert len(service.contacts()) == 6 and len(pc.events()) == 1


def test_the_rule_for_the_living(pc, service, people):
    service.update("a6", {"deceased": True}, None, BROWSER)
    service.set_device_rules(("alive",))
    assert "Nothing Muster" not in names(pc) and len(names(pc)) == 5


@pytest.mark.parametrize(
    "rules, expected",
    [
        (("phone", "alive"), set()),
        (("phone", "email", "alive"), {"Mail"}),
        (("alive",), {"Mail", "Home", "Born", "Circle", "Nothing"}),
    ],
)
def test_the_living_is_a_condition_not_one_of_the_choices(pc, service, people, rules, expected):
    service.update("a1", {"deceased": True}, None, BROWSER)
    service.set_device_rules(rules)
    assert names(pc) == sorted(f"{n} Muster" for n in expected)


def test_how_many_would_go(pc, service, people):
    assert service.on_device_count() == (6, 6)
    assert service.on_device_count(("phone", "email")) == (2, 6)
    assert len(pc.contacts()) == 6


def test_unknown_rules_are_refused(service):
    from peoplebase.vcard import InvalidInput

    with pytest.raises(InvalidInput):
        service.set_device_rules(("shoe_size",))


def test_one_circle_can_be_chosen(pc, service, people):
    add(pc, "a7", "Work", "CATEGORIES:Old friends")
    service.set_device_rules(("circle:Family",))
    assert names(pc) == ["Circle Muster"]
    service.set_device_rules(("phone", "circle:Old friends"))
    assert names(pc) == ["Phone Muster", "Work Muster"]
    assert service.store.device_rules() == ("phone", "circle:Old friends")


def test_a_circle_nobody_has_is_refused(service, people):
    from peoplebase.vcard import InvalidInput

    for rule in ("circle:Famly", "circle:"):
        with pytest.raises(InvalidInput):
            service.set_device_rules((rule,))


def test_the_rule_follows_a_renamed_circle(pc, service, people):
    service.set_device_rules(("circle:Family",))
    before = pc.etag("a5.vcf")
    service.rename_circle("Family", "Relatives", BROWSER)
    assert service.store.device_rules() == ("circle:Relatives",)
    assert names(pc) == ["Circle Muster"] and pc.etag("a5.vcf") != before


def test_undoing_the_renaming_brings_the_rule_back(pc, service, people):
    service.set_device_rules(("circle:Family",))
    number = service.rename_circle("Family", "Relatives", BROWSER)
    undone = service.restore(number, BROWSER)
    assert service.store.device_rules() == ("circle:Family",) and names(pc) == ["Circle Muster"]
    service.restore(undone, BROWSER)
    assert service.store.device_rules() == ("circle:Relatives",) and names(pc) == ["Circle Muster"]


def test_undoing_a_merge_keeps_the_circle_that_was_chosen(pc, service, people):
    add(pc, "a7", "Work", "CATEGORIES:Work")
    service.set_device_rules(("circle:Family", "circle:Work"))
    number = service.rename_circle("Family", "Work", BROWSER, merge=True)
    assert service.store.device_rules() == ("circle:Work",)
    service.restore(number, BROWSER)
    assert set(service.store.device_rules()) == {"circle:Family", "circle:Work"}
    assert names(pc) == ["Circle Muster", "Work Muster"]


def test_an_interrupted_renaming_takes_the_rule_along_later(pc, service, people, monkeypatch):
    service.set_device_rules(("circle:Family",))
    with monkeypatch.context() as broken:
        broken.setattr(service.dav, "save", lambda *a: (_ for _ in ()).throw(OSError("full")))
        with pytest.raises(OSError):
            service.rename_circle("Family", "Relatives", BROWSER)
    service._finish()
    assert service.store.device_rules() == ("circle:Relatives",) and names(pc) == ["Circle Muster"]


def test_merging_into_a_chosen_circle_says_that_the_devices_change(pc, service, people):
    from peoplebase.service import CircleExists

    add(pc, "a7", "Work", "CATEGORIES:Work")
    service.set_device_rules(("circle:Family",))
    with pytest.raises(CircleExists, match="devices"):
        service.rename_circle("Family", "Work", BROWSER)


def test_removing_a_chosen_circle_does_not_send_everybody(pc, service, people):
    service.set_device_rules(("circle:Family",))
    service.remove_circle("Family", BROWSER)
    assert service.store.device_rules() == ("circle:Family",) and names(pc) == []
    service.set_device_rules(("phone", "circle:Family"))  # still chosen, so still accepted
    assert names(pc) == ["Phone Muster"]


def test_the_choice_of_a_contact_wins_over_the_rules(pc, service, people):
    service.update("a6", {"on_devices": "always"}, None, BROWSER)
    service.update("a1", {"on_devices": "never"}, None, BROWSER)
    service.set_device_rules(("phone",))
    assert names(pc) == ["Nothing Muster"]
    assert service.contact("a2")["off_devices"] == "rules"


def test_a_changed_contact_follows_the_rules(pc, service, people):
    service.set_device_rules(("phone",))
    service.update("a2", {"phones": [{"value": "013", "label": ""}]}, None, BROWSER)
    assert names(pc) == ["Mail Muster", "Phone Muster"]
    pc.put("a1.vcf", vcard("a1", "Phone", "Muster"), etag=pc.etag("a1.vcf"))
    assert names(pc) == ["Mail Muster"] and service.contact("a1")["off_devices"] == "rules"


def test_a_contact_made_on_a_device_stays_there(pc, service):
    service.set_device_rules(("phone",))
    add(pc, "n1", "New")
    assert names(pc) == ["New Muster"]
    assert service.contact("n1")["on_devices"] == "always"
    add(pc, "n2", "Fits", "TEL:1")
    assert service.contact("n2")["on_devices"] == ""
