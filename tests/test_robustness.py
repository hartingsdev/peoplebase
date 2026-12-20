"""Strange, broken or malicious input may only harm itself."""

import base64

import httpx
import pytest
from helpers import ADDRESS_BOOK, CALENDAR, Device, field, read_form, vcard

from peoplebase.dav import Dav
from peoplebase.vcard import InvalidInput, apply, as_dict, parse

BIRTHDAY = "BDAY:1990-05-06"
B64 = base64.b64encode

STRANGE = {
    "control_chars": ["NOTE;ENCODING=QUOTED-PRINTABLE:Hello=0CWorld"],
    "invalid unicode": ["NOTE:a\ufffeb"],
    "year 1": ["BDAY:0001-05-06"],
    "year 190": ["BDAY:0190-05-06"],
    "year 9999": ["BDAY:9999-12-31"],
    "30. february": ["BDAY:1990-02-30"],
    "label as bytes": ["item1.TEL:1", "item1.X-ABLabel;ENCODING=B:aGk="],
    "title as bytes": ["TITLE;ENCODING=b:" + B64(b"Boss").decode()],
    "nickname as bytes": ["NICKNAME;ENCODING=b:/w=="],
}


@pytest.mark.parametrize("lines", STRANGE.values(), ids=STRANGE)
def test_strange_card_breaks_nothing(dav, store, service, tmp_path, pc, lines):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY), new=True)
    pc.put("b2.vcf", vcard("b2", "Ben", "Strange", *lines), new=True)
    assert "Anna Muster" in [k["name"] for k in service.contacts()]
    assert "Ben Strange" in [k["name"] for k in service.contacts()]
    service.upcoming_birthdays(366)
    service.history()
    service.export()
    pc.put("a1.vcf", vcard("a1"), etag=pc.etag("a1.vcf"))
    assert not any("Anna" in t for t in pc.events().values())
    Dav(tmp_path, store)  # restarting works too


def test_display_name_as_bytes(service, pc):
    card = vcard("a1").replace("FN:Anna Muster", "FN;ENCODING=b:" + B64(b"Anna").decode())
    pc.put("a1.vcf", card, new=True)
    assert [k["name"] for k in service.contacts()] == ["Anna"]
    service.export()


def test_broken_card_already_stored_does_not_prevent_starting(tmp_path, store, dav, pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "NOTE:here"), new=True)
    pc.put("b2.vcf", vcard("b2", "Ben", "Muster", BIRTHDAY), new=True)
    (file,) = tmp_path.rglob("contacts/a1.vcf")
    file.write_text(file.read_text().replace("here", "hi\ufffeer"))
    assert len(Dav(tmp_path, store).cards()) == 2


def test_our_own_input_with_forbidden_characters_is_rejected(service):
    for fields in (
        {"first_name": "x\ufffe"},
        {"first_name": "A", "note": "x\x0cy"},
        {"first_name": "\ud800"},
    ):
        with pytest.raises(InvalidInput):
            service.create(fields, "Test")


@pytest.mark.parametrize("year", ["0001", "1604", "1799", "2201"])
def test_nonsensical_years_are_rejected(year):
    with pytest.raises(InvalidInput):
        apply(None, {"uid": "a", "first_name": "A", "birthday": f"{year}-05-06"})


def test_card_without_display_name_or_uid_is_completed(pc, service):
    without_fn = vcard("a1").replace("FN:Anna Muster\r\n", "")
    assert pc.put("a1.vcf", without_fn, new=True).status_code == 201
    without_uid = vcard("b2", "Ben").replace("UID:b2\r\n", "")
    assert pc.put("b2.vcf", without_uid, new=True).status_code == 201
    assert pc.put("b2.vcf", without_uid, etag=pc.etag("b2.vcf")).status_code == 204
    assert [k["name"] for k in service.contacts()] == ["Anna Muster", "Ben Muster"]


# --- Protecting the address book ---


def test_address_book_cannot_be_repurposed(pc, service):
    pc.put("a1.vcf", vcard("a1"), new=True)
    gone = (
        '<D:propertyupdate xmlns:D="DAV:"><D:remove><D:prop><D:resourcetype/></D:prop></D:remove>'
        "</D:propertyupdate>"
    )
    assert pc.http.request("PROPPATCH", ADDRESS_BOOK, content=gone).status_code == 403
    assert len(service.contacts()) == 1


def test_double_prefix_behind_the_proxy_bypasses_nothing(server, store, service):
    password = store.create_key("Phone", "dav")
    headers = {"X-Forwarded-For": "1.2.3.4", "X-Forwarded-Prefix": "/dav", "Content-Type": "text/vcard"}
    with httpx.Client(base_url=server, auth=("me", password), headers=headers) as g:
        assert g.put("/dav/dav/me/contacts/a1.vcf", content=vcard("a1")).status_code in (403, 404)
        assert service.contacts() == []
        assert g.put("/dav/me/contacts/a1.vcf", content=vcard("a1")).status_code == 201
        assert len(service.history()) == 1


def test_uploading_without_a_length(server, store, service):
    def in_pieces():
        yield vcard("a1").encode()[:30]
        yield vcard("a1").encode()[30:]

    password = store.create_key("Phone", "dav")
    response = httpx.put(
        server + "/dav/me/contacts/a1.vcf",
        content=in_pieces(),
        auth=("me", password),
        headers={"Content-Type": "text/vcard"},
    )
    assert response.status_code == 201 and len(service.contacts()) == 1


def test_card_that_is_too_big_is_rejected(pc):
    huge = vcard("a1", "Anna", "Muster", "NOTE:" + "x" * 21_000_000)
    assert pc.put("a1.vcf", huge, new=True).status_code == 413


# --- Preserving details we don't know ---


@pytest.mark.parametrize(
    "line",
    [
        "X-ANDROID-CUSTOM:vnd.android.cursor.item/relation;Otto;14;;;",
        "X-OTHER:a\\;b,c;d\\\\e\\nf",
        "URL:https://example.org/a;b,c",
        "CATEGORIES:Choir,Family",
    ],
)
def test_unknown_fields_keep_their_separators(pc, service, line):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", line), new=True)
    assert line in pc.get(ADDRESS_BOOK + "a1.vcf").text.replace("\r\n ", "").splitlines()
    service.update("a1", {"job": "Boss"}, None, "Test")
    assert line in pc.get(ADDRESS_BOOK + "a1.vcf").text.replace("\r\n ", "").splitlines()


def test_custom_labels_with_a_comma_stay_readable(pc, service):
    pc.put("a1.vcf", vcard("a1", "A", "B", "item1.TEL:1", "item1.X-ABLabel:Grandma\\, Grandpa"), new=True)
    assert service.contact("a1")["phones"][0]["label"] == "Grandma, Grandpa"


def test_address_with_po_box_extra_and_line_break_stays_complete():
    card = vcard("a1", "A", "B", "ADR;TYPE=HOME:Box 9;c/o Otto;Street 1\\nCourtyard;Town;;12345;D")
    (old,) = as_dict(parse(card))["addresses"]
    assert (old["po_box"], old["extra"], old["street"]) == ("Box 9", "c/o Otto", "Street 1\nCourtyard")
    new = apply(card, {"addresses": [old, {"street": "Street 2", "city": "X"}]})
    assert as_dict(parse(new))["addresses"][0] == old
    new = apply(card, {"addresses": [{**old, "postal_code": "54321"}]})
    assert field(new, "ADR") == "Box 9;c/o Otto;Street 1\\nCourtyard;Town;;54321;D"


def test_renamed_company_has_the_new_name_everywhere():
    card = apply(None, {"uid": "a", "company": "Old GmbH"})
    assert as_dict(parse(apply(card, {"company": "New GmbH"})))["name"] == "New GmbH"


def test_title_stays_in_the_display_name():
    card = (
        vcard("a1")
        .replace("FN:Anna Muster", "FN:Dr. Anna Muster")
        .replace("N:Muster;Anna;;;", "N:Muster;Anna;;Dr.;")
    )
    assert as_dict(parse(apply(card, {"last_name": "New"})))["name"] == "Dr. Anna New"


# --- Other ---


@pytest.mark.parametrize("uid", ["AB/cd+1=", "x?y#z%41", "..", "a b", "~YWJj", "ü"])
def test_contacts_with_an_unusual_uid_can_be_edited_in_the_browser(server, pc, service, uid):
    import re

    pc.put("a1.vcf", vcard(uid), new=True)
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as me:
        me.get("/login")
        (address,) = re.findall(r'href="(/contacts/[^"]+)"', me.get("/people").text)
        assert "Anna Muster" in me.get(address).text
        details = read_form(me.get(address + "/edit").text) | {"note": "x"}
        assert me.post(address + "/edit", data=details).status_code == 200
    assert service.contact(uid)["note"] == "x"


def test_token_with_a_mismatching_algorithm_is_rejected(server, identity_provider):
    parts = identity_provider.sign().split(".")
    parts[0] = base64.urlsafe_b64encode(b'{"alg":"ES256","kid":"k1","typ":"JWT"}').decode().rstrip("=")
    headers = {"Authorization": "Bearer " + ".".join(parts)}
    assert httpx.post(server + "/mcp", json={}, headers=headers).status_code == 401


def test_signing_out_invalidates_copied_cookies_too(server):
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as me:
        me.get("/login")
        copy = dict(me.cookies)
        me.post("/logout")
    assert httpx.get(server + "/", cookies=copy).status_code == 303


def test_failed_creation_leaves_no_half_contact(service, store, monkeypatch):
    def broken(*_):
        raise OSError("Disk full")

    monkeypatch.setattr(store, "set_extras", broken)
    with pytest.raises(OSError):
        service.create({"first_name": "Anna", "note": "x"}, "Test")
    assert service.contacts() == []


def test_device_is_told_success_if_only_the_history_fails(pc, store, monkeypatch):
    def broken(*_):
        raise OSError("Disk full")

    monkeypatch.setattr(store, "record", broken)
    assert pc.put("a1.vcf", vcard("a1", "Anna", "Muster", BIRTHDAY), new=True).status_code == 201
    assert len(pc.events()) == 1


def test_the_name_of_the_internal_user_gives_no_more_rights(dav, store):
    """Any user name works with the right password. `system` may do everything inside the app."""
    device = Device(dav, store.create_key("Phone", "dav"), "system")
    assert device.propfind(ADDRESS_BOOK).status_code == 207
    assert device.delete(CALENDAR).status_code == device.delete(ADDRESS_BOOK).status_code == 403
    assert device.put("x.ics", "x", book=CALENDAR).status_code == 403
    assert Device(dav, "wrong", "system").propfind("/").status_code == 401
