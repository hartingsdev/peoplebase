"""Was die Oberfläche zeigt und wie sie sich im Browser verhält."""

import re

import pytest
from playwright.sync_api import sync_playwright

from peoplebase.web import anfang, artengruppen, initialen, umfeld


@pytest.mark.parametrize(
    "name, buchstabe",
    [("Änne", "A"), ("émile", "E"), ("Łukasz", "L"), ("3M", "#"), ("„Die Werkstatt“", "#"), ("", "#")],
)
def test_register_buchstabe(name, buchstabe):
    assert anfang(name) == buchstabe


def test_initialen():
    assert initialen({"vorname": "Änne", "nachname": "Muster", "name": "Änne Muster"}) == "ÄM"
    assert initialen({"vorname": "", "nachname": "", "name": "Stadtwerke Beispiel"}) == "S"


def test_jede_beziehung_hat_genau_einen_platz_in_auswahl_und_anzeige():
    from peoplebase.beziehungen import ARTEN

    auswahl = [art for _, arten in artengruppen() for art, _ in arten]
    assert sorted(auswahl) == sorted(ARTEN)
    u = umfeld([{"uid": "x", "art": a} for a in ARTEN], {"x": {"name": "X"}})
    gezeigt = [*u["oben"], u["neben"], *u["unten"], *(g for _, g in u["kreise"])]
    assert sorted(p["art"] for gruppe in gezeigt for p in gruppe) == sorted(ARTEN)


def test_familie_steht_nach_generationen(ich, verwaltung):
    uid = {n: verwaltung.anlegen({"vorname": n}, "Test") for n in ("Anna", "Kind", "Oma", "Mutter")}
    for name, art in (("Kind", "kind"), ("Oma", "grosselternteil"), ("Mutter", "elternteil")):
        verwaltung.beziehung_setzen(uid[name], art, uid["Anna"], "Test")
    baum = ich.get(f"/kontakt/{uid['Anna']}").text.split('class="stammbaum"')[1].split("</ol>")[0]
    assert re.findall(r'class="name">(\w+)<', baum) == ["Oma", "Mutter", "Anna", "Kind"]


def test_rueckmeldung_erscheint_genau_einmal(ich):
    antwort = ich.post("/neu", data={"vorname": "Ben"})
    assert "Kontakt angelegt." in antwort.text
    # Im Verlauf steht „Kontakt angelegt“ ohne Punkt, die Rückmeldung hat einen.
    assert "Kontakt angelegt." not in ich.get(antwort.url.path).text


def test_verlauf_verlinkt_nur_vorhandene_kontakte(ich, verwaltung):
    da, weg = (verwaltung.anlegen({"vorname": n}, "Test") for n in ("Da", "Weg"))
    verwaltung.loeschen(weg, "Test")
    seite = ich.get("/verlauf").text
    assert "Heute" in seite and f"/kontakt/{da}" in seite and f"/kontakt/{weg}" not in seite


def test_suche_beim_tippen(server, verwaltung):
    for name in ("Anna", "Ben"):
        verwaltung.anlegen({"vorname": name}, "Test")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        seite = browser.new_page()
        fehler = []
        seite.on("console", lambda m: fehler.append(m.text) if m.type == "error" else None)
        seite.goto(server + "/anmelden")
        seite.locator("[name=suche]").press_sequentially("ann")
        seite.get_by_text("1 gefunden").wait_for()
        assert seite.locator("#ergebnis li").count() == 1 and seite.url.endswith("?suche=ann")
        seite.locator("[name=suche]").fill("")
        seite.get_by_text("2 Kontakte").wait_for()
        browser.close()
    assert fehler == []


def test_besondere_buchstaben_im_register():
    from peoplebase.web import anfang

    assert [anfang(n) for n in ("Łukasz", "Ørjan", "Änne", "ßa", "3M")] == ["L", "O", "A", "S", "#"]
