"""Behaviour with cards as eM Client 11 really writes them (from the trial on 19 December 2026)."""

import httpx
from helpers import ADDRESS_BOOK, field, read_form

from peoplebase.vcard import apply, as_dict, parse

CARD = "\r\n".join(
    [
        "BEGIN:VCARD",
        "VERSION:3.0",
        "PRODID:-//MailClient.VObject/11.0.1841.0",
        "UID:a1",
        "BDAY;X-APPLE-OMIT-YEAR=1604:1604-05-06",
        "FN:Ben Muster",
        "N:Muster;Ben;;;",
        "NOTE:Test",
        "REV:2026-12-19T22:43:28Z",
        "SORT-STRING:Muster\\, Ben",
        "END:VCARD",
        "",
    ]
)


def test_note_from_em_client_appears_in_the_browser_and_vice_versa(server, pc, service):
    pc.put("a1.vcf", CARD, new=True)
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as me:
        me.get("/login")
        assert "Test" in me.get("/contacts/a1").text
        details = read_form(me.get("/contacts/a1/edit").text)
        assert details["note"] == ["Test"]
        me.post("/contacts/a1/edit", data=details | {"note": "Test 1234\r\nline; two, three"})
    assert field(pc.get(ADDRESS_BOOK + "a1.vcf").text, "NOTE") == "Test 1234\\nline\\; two\\, three"
    assert service.contact("a1")["note"] == "Test 1234\nline; two, three"


def test_deleting_the_note_on_the_device_deletes_it_everywhere(pc, service):
    pc.put("a1.vcf", CARD, new=True)
    pc.put("a1.vcf", CARD.replace("NOTE:Test\r\n", ""), etag=pc.etag("a1.vcf"))
    assert service.contact("a1")["note"] == ""


def test_how_met_stays_in_the_app_only(pc, service):
    pc.put("a1.vcf", CARD, new=True)
    service.update("a1", {"how_met": "Choir"}, None, "Test")
    assert "Choir" not in pc.get(ADDRESS_BOOK + "a1.vcf").text


def test_unchanged_note_does_not_rewrite_the_contact(pc, service):
    pc.put("a1.vcf", CARD.replace("NOTE:Test", "NOTE:Test\\ntwo "), new=True)
    etag = pc.etag("a1.vcf")
    service.update("a1", {"note": "Test\r\ntwo", "gender": "m"}, None, "Test")
    assert pc.etag("a1.vcf") == etag


def test_several_notes_are_not_lost():
    card = CARD.replace("NOTE:Test", "NOTE:one\r\nNOTE:two")
    assert as_dict(parse(card))["note"] == "one\ntwo"
    assert as_dict(parse(apply(card, {"note": "one\ntwo\nthree"})))["note"] == "one\ntwo\nthree"


def test_renaming_leaves_no_old_sort_name_behind():
    assert field(apply(CARD, {"last_name": "New"}), "SORT-STRING") is None
    assert field(apply(CARD, {"job": "Cook"}), "SORT-STRING") == "Muster\\, Ben"
