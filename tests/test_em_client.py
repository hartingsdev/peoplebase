"""Verhalten mit Karten, wie eM Client 11 sie wirklich schreibt (aus der Probe vom 19.12.2026)."""

import httpx
from helpers import BUCH, feld, formular

from peoplebase.vcard import als_dict, anwenden, lesen

KARTE = "\r\n".join(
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


def test_notiz_aus_em_client_erscheint_im_browser_und_umgekehrt(server, pc, verwaltung):
    pc.put("a1.vcf", KARTE, neu=True)
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as ich:
        ich.get("/anmelden")
        assert "Test" in ich.get("/kontakt/a1").text
        angaben = formular(ich.get("/kontakt/a1/bearbeiten").text)
        assert angaben["notiz"] == ["Test"]
        ich.post("/kontakt/a1/bearbeiten", data=angaben | {"notiz": "Test 1234\r\nZeile; zwei, drei"})
    assert feld(pc.get(BUCH + "a1.vcf").text, "NOTE") == "Test 1234\\nZeile\\; zwei\\, drei"
    assert verwaltung.kontakt("a1")["notiz"] == "Test 1234\nZeile; zwei, drei"


def test_notiz_am_geraet_loeschen_loescht_sie_ueberall(pc, verwaltung):
    pc.put("a1.vcf", KARTE, neu=True)
    pc.put("a1.vcf", KARTE.replace("NOTE:Test\r\n", ""), etag=pc.etag("a1.vcf"))
    assert verwaltung.kontakt("a1")["notiz"] == ""


def test_woher_bleibt_nur_in_der_anwendung(pc, verwaltung):
    pc.put("a1.vcf", KARTE, neu=True)
    verwaltung.aendern("a1", {"kennengelernt": "Chor"}, None, "Test")
    assert "Chor" not in pc.get(BUCH + "a1.vcf").text


def test_unveraenderte_notiz_schreibt_den_kontakt_nicht_neu(pc, verwaltung):
    pc.put("a1.vcf", KARTE.replace("NOTE:Test", "NOTE:Test\\nzwei "), neu=True)
    etag = pc.etag("a1.vcf")
    verwaltung.aendern("a1", {"notiz": "Test\r\nzwei", "geschlecht": "m"}, None, "Test")
    assert pc.etag("a1.vcf") == etag


def test_mehrere_notizen_gehen_nicht_verloren():
    karte = KARTE.replace("NOTE:Test", "NOTE:eins\r\nNOTE:zwei")
    assert als_dict(lesen(karte))["notiz"] == "eins\nzwei"
    assert als_dict(lesen(anwenden(karte, {"notiz": "eins\nzwei\ndrei"})))["notiz"] == "eins\nzwei\ndrei"


def test_umbenennen_laesst_keinen_alten_sortiernamen_zurueck():
    assert feld(anwenden(KARTE, {"nachname": "Neu"}), "SORT-STRING") is None
    assert feld(anwenden(KARTE, {"beruf": "Koch"}), "SORT-STRING") == "Muster\\, Ben"
