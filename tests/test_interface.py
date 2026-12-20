"""Was die Oberfläche zeigt und wie sie sich im Browser verhält."""

import pytest
from playwright.sync_api import expect, sync_playwright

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
    from peoplebase.relationships import ARTEN

    auswahl = [art for _, arten in artengruppen() for art, _ in arten]
    assert sorted(auswahl) == sorted(ARTEN)
    gezeigt = umfeld([{"uid": "x", "art": a} for a in ARTEN], {"x": {"name": "X"}})
    assert sorted(p["art"] for _, gruppe in gezeigt for p in gruppe) == sorted(ARTEN)


def test_familie_steht_nach_generationen():
    arten = ("kind", "elternteil", "verheiratet", "grosselternteil")
    ((name, gruppe),) = umfeld([{"uid": "x", "art": a} for a in arten], {"x": {"name": "X"}})
    assert name == "Familie"
    assert [p["art"] for p in gruppe] == ["grosselternteil", "elternteil", "verheiratet", "kind"]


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


@pytest.fixture
def browser(server):
    """Ein angemeldeter Browser. Jede Fehlermeldung der Seite lässt den Test scheitern."""
    with sync_playwright() as p:
        chromium = p.chromium.launch()
        seite = chromium.new_page(viewport={"width": 1280, "height": 850}, base_url=server)
        fehler = []
        seite.on("console", lambda m: fehler.append(m.text) if m.type == "error" else None)
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        seite.goto("/anmelden")
        seite.erlaubte_fehler = ()
        yield seite
        chromium.close()
    assert [f for f in fehler if not any(e in f for e in seite.erlaubte_fehler)] == []


@pytest.fixture
def anna(verwaltung):
    telefone = [{"wert": "+49 111", "label": "Mobil"}]
    return verwaltung.anlegen({"vorname": "Anna", "kennengelernt": "Chor", "telefone": telefone}, "Test")


def test_suche_beim_tippen_in_beiden_ansichten(browser, verwaltung, anna):
    verwaltung.anlegen({"vorname": "Ben"}, "Test")
    for pfad in ("/", "/menschen"):
        browser.goto(pfad)
        browser.keyboard.press("/")
        browser.keyboard.type("cho")
        expect(browser.locator("#treffer a")).to_have_count(1)
        assert "Anna" in browser.locator("#treffer").inner_text()
    browser.keyboard.press("Enter")
    browser.wait_for_url(f"**/kontakt/{anna}*")
    assert browser.locator("#person h1").inner_text() == "Anna"


def test_person_oeffnet_sich_ohne_seitenwechsel(browser, verwaltung, anna):
    ben = verwaltung.anlegen({"vorname": "Ben"}, "Test")
    browser.goto("/menschen")
    browser.evaluate("window.dieselbeSeite = true")
    for uid, name in ((anna, "Anna"), (ben, "Ben")):
        browser.locator(".eintrag", has_text=name).click()
        browser.wait_for_url(f"**/kontakt/{uid}")
        assert browser.locator("#person h1").inner_text() == name
        assert browser.locator(".eintrag[aria-current]").count() == 1
    assert browser.evaluate("window.dieselbeSeite")
    browser.go_back()
    browser.locator("#person h1", has_text="Anna").wait_for()


def test_wert_anklicken_und_aendern(browser, verwaltung, anna):
    browser.goto(f"/kontakt/{anna}")
    browser.locator("[data-feld=telefone]").first.click()
    browser.keyboard.press("Control+A")
    browser.keyboard.type("+49 222")
    browser.keyboard.press("Enter")
    browser.locator("[data-feld=telefone]", has_text="+49 222").wait_for()
    assert verwaltung.kontakt(anna)["telefone"] == [{"wert": "+49 222", "label": "Mobil"}]

    browser.locator("[data-feld=kennengelernt]").click()
    browser.keyboard.type("XX")
    browser.keyboard.press("Escape")
    assert browser.locator("[data-feld=kennengelernt]").inner_text() == "Chor"

    browser.locator("[data-feld=notiz]").click()
    browser.keyboard.type("eins")
    browser.keyboard.press("Enter")
    browser.keyboard.type("zwei")
    browser.locator("#person h1").click()  # Verlassen speichert
    browser.locator("[data-feld=notiz]", has_text="zwei").wait_for()
    k = verwaltung.kontakt(anna)
    assert (k["kennengelernt"], k["notiz"]) == ("Chor", "eins\nzwei")


def test_startseite_merkt_woher_und_zeigt_person_als_blatt(browser, verwaltung, anna):
    lena = verwaltung.anlegen({"vorname": "Lena"}, "Handy")
    browser.goto("/")
    browser.locator(".frage .chips button", has_text="Chor").click()
    browser.locator(".erfolg", has_text="Gemerkt: Lena, Chor.").wait_for()
    assert verwaltung.kontakt(lena)["kennengelernt"] == "Chor"
    browser.locator(".galerie a", has_text="Anna").click()
    browser.locator("#blatt #person h1", has_text="Anna").wait_for()
    browser.keyboard.press("Escape")
    assert not browser.locator("#blatt").is_visible()


def test_eintrag_hinzufuegen_aendern_und_fehler_ohne_seitenwechsel(browser, verwaltung, anna):
    browser.goto("/")
    browser.locator(".galerie a", has_text="Anna").click()
    browser.locator(".dazu summary", has_text="Ereignis").click()
    expect(browser.locator(".dazu details[open] [name=titel]")).to_be_focused()
    browser.keyboard.type("Umzug nach Köln")
    datum = browser.locator(".dazu details[open] [name=datum]")
    datum.fill("irgendwann")
    browser.keyboard.press("Enter")
    browser.locator(".dazu .fehler", has_text="ist kein Datum").wait_for()
    datum.fill("9.2020")
    browser.keyboard.press("Enter")
    zeile = browser.locator("#blatt .eintragszeile", has_text="Umzug nach Köln")
    expect(zeile).to_contain_text("September 2020")
    zeile.hover()
    zeile.locator("summary").click()
    expect(zeile.locator("[name=titel]")).to_be_focused()
    browser.keyboard.press("Control+A")
    browser.keyboard.type("Umzug nach Bonn")
    browser.keyboard.press("Enter")
    expect(browser.locator("#blatt .eintragszeile")).to_contain_text("Umzug nach Bonn")
    (e,) = verwaltung.kontakt(anna)["eintraege"]["ereignis"]
    assert (e["titel"], e["datum"]) == ("Umzug nach Bonn", "2020-09")
    # Die Antwort auf den ersten Versuch war ein Fehler 400, den meldet auch die Konsole.
    browser.erlaubte_fehler = ("400",)


def test_netz_auswaehlen(browser, verwaltung, anna):
    ben = verwaltung.anlegen({"vorname": "Ben", "geschlecht": "m"}, "Test")
    verwaltung.beziehung_setzen(ben, "kind", anna, "Test")
    browser.goto("/netz")
    browser.locator(".knoten", has_text="Anna").click()
    browser.locator("#netzperson h1", has_text="Anna").wait_for()
    expect(browser.locator(".rolle", has_text="Sohn")).to_have_count(1)
    browser.locator("#netzperson a[data-person]", has_text="Ben").click()
    browser.locator("#netzperson h1", has_text="Ben").wait_for()
    expect(browser.locator(".rolle", has_text="Elternteil")).to_have_count(1)
    browser.reload()
    browser.locator("#netzperson h1", has_text="Ben").wait_for()


def test_besondere_buchstaben_im_register():
    from peoplebase.web import anfang

    assert [anfang(n) for n in ("Łukasz", "Ørjan", "Änne", "ßa", "3M")] == ["L", "O", "A", "S", "#"]
