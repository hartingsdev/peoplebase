"""Acceptance tests of the sync, from the point of view of the devices."""

import pytest
from helpers import ADDRESS_BOOK, CALENDAR, Device, field, vcard

from peoplebase.dav import Dav
from peoplebase.store import Store

BIRTHDAY = "BDAY:1990-05-06"


# --- Access ---------------------------------------------------------------


def test_wrong_password_is_rejected(dav):
    response = Device(dav, "wrong").propfind("/me/")
    assert response.status_code == 401
    assert "Basic" in response.headers["WWW-Authenticate"]


def test_revoked_device_no_longer_gets_in_but_the_other_does(dav, store, pc, phone):
    number = next(k["id"] for k in store.list_keys() if k["name"] == "Phone")
    store.revoke_key(number)
    assert phone.propfind("/me/").status_code == 401
    assert pc.propfind("/me/").status_code == 207


def test_api_key_is_not_valid_for_sync(dav, store):
    assert Device(dav, store.create_key("Script", "api")).propfind("/me/").status_code == 401


def test_sign_in_cannot_be_faked_with_headers(dav):
    g = Device(dav, "wrong")
    for headers in ("X-Remote-User", "Remote-User"):
        assert g.http.get(ADDRESS_BOOK, headers={headers: "system"}).status_code == 401


def test_apps_find_address_book_and_calendar(pc):
    start = pc.propfind("/me/", fields="<CR:addressbook-home-set/><C:calendar-home-set/>").text
    assert start.count("/me/") >= 2
    items = pc.propfind("/me/", depth="1", fields="<D:resourcetype/><D:displayname/>").text
    assert ADDRESS_BOOK in items and CALENDAR in items
    assert "Contacts" in items and "Birthdays" in items


# --- Birthdays ------------------------------------------------------------


def test_saving_ten_times_gives_exactly_one_birthday(pc, phone):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY), new=True)
    for i in range(10):
        r = pc.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY, f"TEL:{i}"), etag=pc.etag("a1.vcf"))
        assert r.status_code == 204
    (event,) = phone.events().values()
    assert field(event, "DTSTART") == "19900506"
    assert "Anna Muster" in field(event, "SUMMARY")


def test_saving_without_a_new_birthday_leaves_the_calendar_untouched(pc, phone):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY), new=True)
    token, _, _ = phone.sync(CALENDAR)
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY, "TEL:1"), etag=pc.etag("a1.vcf"))
    assert phone.sync(CALENDAR, token) == (token, set(), set())


def test_changed_birthday_is_reported_as_a_change_of_the_same_event(pc, phone):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY), new=True)
    token, (event,), _ = phone.sync(CALENDAR)
    uid = field(phone.get(event).text, "UID")
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1991-07-08"), etag=pc.etag("a1.vcf"))
    _, changed, gone = phone.sync(CALENDAR, token)
    assert (changed, gone) == ({event}, set())
    text = phone.get(event).text
    assert field(text, "DTSTART") == "19910708" and field(text, "UID") == uid


@pytest.mark.parametrize("how", ["birthday removed", "contact deleted"])
def test_removed_birthday_is_reported_as_deleted(pc, phone, how):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY), new=True)
    token, (event,), _ = phone.sync(CALENDAR)
    if how == "birthday removed":
        pc.put("a1.vcf", vcard("a1"), etag=pc.etag("a1.vcf"))
    else:
        pc.delete(ADDRESS_BOOK + "a1.vcf", pc.etag("a1.vcf"))
    _, changed, gone = phone.sync(CALENDAR, token)
    assert (changed, gone) == (set(), {event})
    assert phone.events() == {}


@pytest.mark.parametrize(
    "line",
    ["BDAY:--0506", "BDAY:--05-06", "BDAY;X-APPLE-OMIT-YEAR=1604:1604-05-06", "BDAY;VALUE=date:1604-05-06"],
)
def test_birthday_without_a_year_appears_without_one(pc, line):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", line), new=True)
    (event,) = pc.events().values()
    assert field(event, "DTSTART").endswith("0506")
    assert field(event, "SUMMARY") == "Birthday: Anna Muster"


@pytest.mark.parametrize("line", ["BDAY:19900506", "BDAY:1990-05-06T00:00:00Z", "BDAY;VALUE=date:1990-05-06"])
def test_other_notations_of_the_date(pc, line):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", line), new=True)
    (event,) = pc.events().values()
    assert field(event, "DTSTART") == "19900506"
    assert field(event, "SUMMARY") == "Birthday: Anna Muster (1990)"


def test_29_february_appears_every_year(pc):
    from datetime import datetime

    from dateutil.rrule import rrulestr

    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:2000-02-29"), new=True)
    (event,) = pc.events().values()
    rule = rrulestr(field(event, "RRULE"), dtstart=datetime(2000, 2, 29))
    days = [d.strftime("%m-%d") for d in rule.between(datetime(2026, 1, 1), datetime(2029, 1, 1))]
    assert days == ["02-28", "02-28", "02-29"]


def test_unreadable_birthday_does_not_prevent_saving(pc):
    assert pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:sometime"), new=True).status_code == 201
    assert pc.events() == {}


def test_calendar_is_read_only(pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY), new=True)
    ((name, text),) = pc.events().items()
    new = pc.http.put(name, content=text.replace("Anna", "Otto"), headers={"Content-Type": "text/calendar"})
    assert new.status_code == 403
    assert pc.delete(name).status_code == 403
    assert pc.delete(CALENDAR).status_code == 403
    assert pc.events() == {name: text}


# --- Contacts -------------------------------------------------------------


def test_new_phone_number_does_not_create_a_second_contact(pc, phone):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), new=True)
    phone.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1", "TEL:2"), etag=phone.etag("a1.vcf"))
    (text,) = pc.contacts().values()
    assert "TEL:1" in text and "TEL:2" in text


def test_same_uid_under_another_name_is_rejected(pc):
    pc.put("a1.vcf", vcard("a1"), new=True)
    assert pc.put("other.vcf", vcard("a1"), new=True).status_code == 409
    assert len(pc.contacts()) == 1


def test_sending_back_unchanged_changes_nothing(pc, phone, store):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), new=True)
    token, _, _ = phone.sync(ADDRESS_BOOK)
    etag, entries = phone.etag("a1.vcf"), len(store.history())
    phone.put("a1.vcf", phone.get(ADDRESS_BOOK + "a1.vcf").text, etag=etag)
    assert phone.etag("a1.vcf") == etag
    assert len(store.history()) == entries
    assert phone.sync(ADDRESS_BOOK, token)[1:] == (set(), set())


def test_deleting_the_last_phone_number_arrives(pc, phone):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), new=True)
    phone.put("a1.vcf", vcard("a1"), etag=phone.etag("a1.vcf"))
    assert field(pc.get(ADDRESS_BOOK + "a1.vcf").text, "TEL") is None


def test_reordering_leaves_labels_with_their_number(pc, phone):
    a = ("item1.TEL:111", "item1.X-ABLabel:Garden")
    b = ("item2.TEL:222", "item2.X-ABLabel:Workshop")
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", *a, *b), new=True)
    phone.put("a1.vcf", vcard("a1", "Anna", "Muster", *b, *a), etag=phone.etag("a1.vcf"))
    lines = pc.get(ADDRESS_BOOK + "a1.vcf").text.lower().splitlines()
    for number, label in (("111", "garden"), ("222", "workshop")):
        group = next(z for z in lines if z.endswith(number)).split(".")[0]
        assert f"{group}.x-ablabel:{label}" in lines


def test_unknown_fields_are_preserved(pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "X-CUSTOM;X-KIND=b:Value\\, with comma"), new=True)
    assert "X-CUSTOM;X-KIND=b:Value\\, with comma" in pc.get(ADDRESS_BOOK + "a1.vcf").text


def test_deleting_removes_exactly_this_contact(pc, phone):
    for uid in ("a1", "b2", "c3"):
        pc.put(uid + ".vcf", vcard(uid, uid, "Muster", BIRTHDAY), new=True)
    token, _, _ = pc.sync(ADDRESS_BOOK)
    phone.delete(ADDRESS_BOOK + "b2.vcf", phone.etag("b2.vcf"))
    assert pc.sync(ADDRESS_BOOK, token)[1:] == (set(), {ADDRESS_BOOK + "b2.vcf"})
    assert set(pc.contacts()) == {ADDRESS_BOOK + "a1.vcf", ADDRESS_BOOK + "c3.vcf"}
    assert len(pc.events()) == 2


def test_concurrent_change_is_rejected_instead_of_overwritten(pc, phone):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), new=True)
    old = phone.etag("a1.vcf")
    assert pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:2"), etag=old).status_code == 204
    assert phone.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:3"), etag=old).status_code == 412
    assert phone.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:3")).status_code == 412
    assert phone.delete(ADDRESS_BOOK + "a1.vcf", old).status_code == 412
    assert field(pc.get(ADDRESS_BOOK + "a1.vcf").text, "TEL") == "2"


def test_whole_address_book_cannot_be_deleted_replaced_or_moved(pc):
    pc.put("a1.vcf", vcard("a1"), new=True)
    assert pc.delete(ADDRESS_BOOK).status_code == 403
    assert (
        pc.http.put(ADDRESS_BOOK, content=vcard("b2"), headers={"Content-Type": "text/vcard"}).status_code
        >= 400
    )
    target = {"Destination": "http://test/me/contacts/b2.vcf"}
    assert pc.http.request("MOVE", ADDRESS_BOOK + "a1.vcf", headers=target).status_code == 403
    assert set(pc.contacts()) == {ADDRESS_BOOK + "a1.vcf"}


def test_unknown_token_is_rejected_so_that_the_app_reloads(pc):
    response = pc.http.request(
        "REPORT",
        ADDRESS_BOOK,
        content='<D:sync-collection xmlns:D="DAV:"><D:sync-token>http://radicale.org/ns/sync/'
        + "0" * 64
        + "</D:sync-token><D:prop><D:getetag/></D:prop></D:sync-collection>",
    )
    assert response.status_code in (403, 409)
    assert "valid-sync-token" in response.text


# --- History and restart --------------------------------------------------


def test_history_records_who_changed_what(pc, phone, store):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), new=True)
    phone.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:2"), etag=phone.etag("a1.vcf"))
    phone.delete(ADDRESS_BOOK + "a1.vcf", phone.etag("a1.vcf"))
    gone, changed, new = store.history("a1")
    assert [e["actor"] for e in (new, changed, gone)] == ["eM Client", "Phone", "Phone"]
    assert new["before"] is None and "TEL:1" in new["after"]
    assert "TEL:1" in changed["before"] and "TEL:2" in changed["after"]
    assert "TEL:2" in gone["before"] and gone["after"] is None


def test_rejected_change_is_not_in_the_history(pc, store):
    pc.put("a1.vcf", vcard("a1"), new=True)
    pc.put("a1.vcf", vcard("a1", "Otto"), etag='"wrong"')
    assert len(store.history()) == 1


def test_restart_keeps_data_access_and_token(tmp_path, store):
    password = store.create_key("Phone", "dav")
    g = Device(Dav(tmp_path, store), password)
    g.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY), new=True)
    tokens = g.sync(ADDRESS_BOOK)[0], g.sync(CALENDAR)[0]
    g = Device(Dav(tmp_path, Store(tmp_path)), password)
    assert g.sync(ADDRESS_BOOK, tokens[0]) == (tokens[0], set(), set())
    assert g.sync(CALENDAR, tokens[1]) == (tokens[1], set(), set())


def test_calendar_heals_itself_at_start(tmp_path, store):
    password = store.create_key("Phone", "dav")
    g = Device(Dav(tmp_path, store), password)
    g.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY), new=True)
    (file,) = tmp_path.rglob("birthdays/*.ics")
    file.unlink()
    assert g.events() == {}
    assert len(Device(Dav(tmp_path, store), password).events()) == 1


@pytest.mark.parametrize(
    "path", ["/me//contacts/a1.vcf", "/me/./contacts/a1.vcf", "/x/../me/contacts/a1.vcf"]
)
def test_another_spelling_of_the_path_does_not_bypass_history_and_calendar(dav, store, path):
    import base64
    import io
    from wsgiref.util import setup_testing_defaults

    password = store.create_key("Phone", "dav")
    text = vcard("a1", "Anna", "Muster", BIRTHDAY).encode()
    env = {
        "REQUEST_METHOD": "PUT",
        "PATH_INFO": path,
        "SCRIPT_NAME": "",
        "CONTENT_TYPE": "text/vcard",
        "CONTENT_LENGTH": str(len(text)),
        "wsgi.input": io.BytesIO(text),
        "HTTP_AUTHORIZATION": "Basic " + base64.b64encode(f"me:{password}".encode()).decode(),
    }
    setup_testing_defaults(env)
    status = []
    dav(env, lambda s, k: status.append(s))
    assert status[0].startswith("201")
    assert len(store.history("a1")) == 1
    assert len(Device(dav, password).events()) == 1


def test_umlauts_in_the_file_name(server, store, service):
    import httpx

    password = store.create_key("Phone", "dav")
    headers = {"Content-Type": "text/vcard", "If-None-Match": "*"}
    with httpx.Client(base_url=server + "/dav", auth=("me", password)) as g:
        address = "/me/contacts/%C3%84nne%20M.vcf"
        assert (
            g.put(address, content=vcard("a1", "Änne", "Muster", BIRTHDAY), headers=headers).status_code
            == 201
        )
        assert [e["text"] for e in service.history("a1")] == ["Contact added"]
        service.update("a1", {"job": "Café owner"}, None, "Test")
        assert "Café owner" in g.get(address).text
        assert len(service.contacts()) == 1
        service.delete("a1", "Test")
        assert g.get(address).status_code == 404


def test_devices_cannot_create_more_collections(pc):
    for method in ("MKCOL", "MKCALENDAR"):
        assert pc.http.request(method, "/me/new/").status_code == 403
