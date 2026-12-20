"""Englisch als Vorgabe, Deutsch und jede weitere Sprache als Katalog."""

import json
import re
import sqlite3
import string

import pytest
from helpers import BUCH, KALENDER, feld, formular, vcard
from source_texts import PAKET, alle, sichtbar, vorlagen, woerter
from walkthrough import EIGENE, ansehen, ausloesen, bestuecken, leer

from peoplebase import i18n as spr
from peoplebase.dates import als_iso, als_text
from peoplebase.relationships import ARTEN, PAARE
from peoplebase.store import Store
from peoplebase.vcard import Ungueltig, als_dict, anwenden, lesen

UEBERSETZT = [k for k in spr.KATALOGE if k != spr.STANDARD]
WER = "Weboberfläche"


@pytest.fixture
def sprache():
    return "en"


# --- Kataloge sind vollständig ---


@pytest.mark.parametrize("kuerzel", UEBERSETZT)
def test_katalog_enthaelt_jeden_text_und_keinen_zu_viel(kuerzel):
    katalog, texte = spr.KATALOGE[kuerzel], alle()
    assert len(texte) > 300
    assert texte - katalog.keys() == set(), "fehlt im Katalog"
    assert katalog.keys() - texte == set(), "wird nicht mehr benutzt"
    assert [k for k, w in katalog.items() if not w.strip()] == []


def platzhalter(text):
    return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name is not None)


@pytest.mark.parametrize("kuerzel", UEBERSETZT)
def test_platzhalter_stimmen_ueberein(kuerzel):
    falsch = [q for q, w in spr.KATALOGE[kuerzel].items() if platzhalter(q) != platzhalter(w)]
    assert falsch == []


def test_katalog_ohne_doppelte_eintraege():
    for datei in (PAKET / "locales").glob("*.json"):
        paare = json.loads(datei.read_text(), object_pairs_hook=list)
        assert len({k for k, _ in paare}) == len(paare)


def test_vorlagen_enthalten_keinen_text_ohne_uebersetzung():
    from jinja2 import nodes

    for name, vorlage in vorlagen().items():
        klassen = {b for b in vorlage.find_all(nodes.Block) if b.name == "art"}  # CSS, kein Text
        keine = {ausgabe for b in klassen for ausgabe in b.find_all(nodes.Output)}
        ausgaben = (a for a in vorlage.find_all(nodes.Output) if a not in keine)
        teile = (t for ausgabe in ausgaben for t in ausgabe.nodes)
        html = "".join(t.data if isinstance(t, nodes.TemplateData) else "0" for t in teile)
        uebrig = [t for t in sichtbar(html) if woerter(t.replace("Peoplebase", "").replace("https", ""))]
        assert uebrig == [], name


def test_skripte_enthalten_keine_texte():
    """Was JavaScript anzeigt, steht in data-Attributen der Seite."""
    setzt = re.compile(
        r"""(?:textContent|ariaLabel|"aria-label"|title|placeholder)\s*[=:,]\s*(["'`][^\n;]*)"""
    )
    for datei in (PAKET / "static").glob("*.js"):
        for wert in setzt.findall(datei.read_text()):
            fest = re.sub(r"\$\{[^}]*\}", "", wert).replace("Peoplebase", "")
            assert not woerter(fest), (datei.name, wert)


def test_jede_gegenseitige_beziehung_hat_eine_bezeichnung_fuer_beide():
    assert PAARE.keys() == {art for art, (gegen, *_) in ARTEN.items() if art == gegen}


def test_fehlende_uebersetzung_faellt_auf_englisch_zurueck(monkeypatch):
    monkeypatch.setitem(spr.KATALOGE, "xx", {})
    spr.waehlen("xx")
    assert spr.t("{name} has been deleted.", name="Ben") == "Ben has been deleted."
    assert spr.t("friend|female") == "friend"


# --- Alle Seiten ---


def rundgang(ich, verwaltung, store):
    antworten = leer(ich)
    uid = bestuecken(verwaltung, store)
    return antworten | ansehen(ich, uid) | ausloesen(ich, verwaltung, uid)


def zeigt(antwort):
    html = antwort.headers["content-type"].startswith("text/html")
    return sichtbar(antwort.text) if html else [antwort.text]


def test_jeder_angezeigte_text_kommt_aus_dem_katalog(ich, verwaltung, store, monkeypatch):
    """Mit einer Kunstsprache, die jeden Text einklammert. Was draußen steht, ist nicht übersetzbar."""
    kunst = {q: f"⟦{q.partition('|')[0]}⟧" for q in alle()}
    monkeypatch.setitem(spr.KATALOGE, "xx", kunst)
    store.sprache_setzen("xx")
    erlaubt = woerter(" ".join(EIGENE)) | {"peoplebase", "english", "deutsch", "org", "https"}
    for name, antwort in rundgang(ich, verwaltung, store).items():
        for text in zeigt(antwort):
            rest = text
            while rest != (rest := re.sub("⟦[^⟦⟧]*⟧", " ", rest)):
                pass
            assert woerter(rest) <= erlaubt, (name, text)


@pytest.mark.parametrize("sprache", ["en", "de"])
def test_keine_seite_mischt_die_sprachen(ich, verwaltung, store, sprache):
    texte = {"en": woerter(" ".join(alle())), "de": woerter(" ".join(spr.KATALOGE["de"].values()))}
    andere = texte.pop("de" if sprache == "en" else "en")
    fremd = andere - texte[sprache] - woerter(" ".join(EIGENE))
    # Die Namen der Sprachen und die Arten von Beziehungen, die eine Fehlermeldung aufzählt.
    fremd -= {"deutsch", "english"} | woerter(" ".join(ARTEN).replace("_", " "))
    for name, antwort in rundgang(ich, verwaltung, store).items():
        assert f'<html lang="{sprache}">' in antwort.text or "<html" not in antwort.text
        for text in zeigt(antwort):
            assert not woerter(text) & fremd, (name, text)


def test_jede_meldung_des_rundgangs_kommt_auch_wirklich_vor(ich, verwaltung, store):
    """Sonst prüften die beiden Tests darüber nur immer dieselbe Fehlerseite."""
    stand = {n: a.status_code for n, a in rundgang(ich, verwaltung, store).items()}
    assert stand["konflikt"] == stand["feld_konflikt"] == stand["eintrag_konflikt2"] == 409
    assert stand["steuerzeichen"] == stand["datum"] == stand["beziehung_selbst"] == 400
    assert stand["unbekannt"] == stand["eintrag_weg"] == stand["verlauf_weg"] == 404
    assert (stand["zu_gross"], stand["fremde_seite"], stand["geloescht"]) == (413, 403, 200)


def test_beispiele_auf_englisch(ich, verwaltung, store):
    uid = bestuecken(verwaltung, store)
    person = " ".join(sichtbar(ich.get(f"/kontakt/{uid['zora']}").text))
    for text in ("Mobile", "Work", "Home", "Since 1 September 2014", "Place: Corge", "Son", "Friend"):
        assert text in person
    heute = " ".join(sichtbar(ich.get("/").text))
    assert "tomorrow" in heute and "turns 43" in heute and "Who are you looking for?" in heute
    verlauf = " ".join(sichtbar(ich.get("/verlauf").text))
    for text in (
        "Contact deleted",
        "Pet removed: Grault",
        "Relationship added: Zora Quill is the parent of Yan",
    ):
        assert text in verlauf
    assert "Changed: Job, Phone" in verlauf and "Relationship removed: " in verlauf
    assert "{n} year" not in person and "1 year old" in ich.get(f"/kontakt/{uid['thud']}").text


# --- Einstellung und Umschalten ---


def test_neue_und_aeltere_datenbanken_beginnen_auf_englisch(tmp_path):
    spr.waehlen("de")
    Store(tmp_path / "neu")
    assert spr.aktuell() == "en"
    spr.waehlen("de")
    db = sqlite3.connect(tmp_path / "peoplebase.sqlite")
    db.execute("CREATE TABLE zusatz (uid TEXT PRIMARY KEY, kennengelernt TEXT NOT NULL DEFAULT '')")
    db.commit()
    db.close()
    Store(tmp_path)
    assert spr.aktuell() == "en"


def test_einstellung_ueberlebt_den_neustart(tmp_path, store):
    store.sprache_setzen("de")
    spr.waehlen("en")
    Store(tmp_path)
    assert spr.aktuell() == "de"


def test_vergessene_sprache_faellt_auf_englisch_zurueck(tmp_path, store):
    store.sprache_setzen("xx")
    Store(tmp_path)
    assert spr.aktuell() == "en" and spr.t("Saved.") == "Saved."


def test_browsersprache_spielt_keine_rolle(ich):
    assert '<html lang="en">' in ich.get("/", headers={"Accept-Language": "de"}).text


def test_umschalten_auf_der_seite(ich):
    seite = ich.get("/zugaenge").text
    assert re.search(r'value="en" lang="en" aria-current="true">English<', seite)
    assert re.search(r'value="de" lang="de">Deutsch<', seite)
    seite = ich.post("/sprache", data={"sprache": "de"}).text
    assert "Die Sprache ist jetzt Deutsch." in seite and "Geräte und KI" in seite
    assert '<html lang="de">' in seite
    assert "Du bist abgemeldet." in ich.post("/abmelden").text
    assert "Diese Anmeldung ist abgelaufen" in ich.get("/anmelden/zurueck").text


def test_umschalten_nur_angemeldet_und_nur_in_bekannte_sprachen(gast, store, ich):
    antwort = ich.post("/sprache", data={"sprache": "../xx"})
    assert antwort.status_code == 400 and "That language isn’t available." in antwort.text
    ich.post("/abmelden")
    gast.post("/sprache", data={"sprache": "de"})
    assert spr.aktuell() == "en"


# --- vCards bleiben, wie sie sind ---

LABELS = (
    "TEL;TYPE=cell,voice:1",
    "TEL;TYPE=WORK;TYPE=FAX:2",
    "item1.TEL:3",
    "item1.X-ABLabel:_$!<Home>!$_",
    "item2.TEL:4",
    "item2.X-ABLabel:Arbeit",
    "item3.TEL:5",
    "item3.X-ABLabel:Mobile",
    "TEL:6",
    "EMAIL;TYPE=HOME:a@example.org",
    "ADR;TYPE=HOME:;;Weg 1;Aachen;;52062;",
    "URL;TYPE=WORK:https://example.org",
    "IMPP;TYPE=HOME:xmpp:a@example.org",
    "CATEGORIES:Arbeit,Chor",
    "BDAY:1990-05-06",
)


@pytest.mark.parametrize("sprache", ["en", "de"])
def test_oeffnen_und_speichern_aendert_die_karte_in_keiner_sprache(ich, pc, verwaltung, sprache):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", *LABELS), neu=True)
    etag, eintraege = pc.etag("a1.vcf"), len(verwaltung.verlauf())
    f = formular(ich.get("/kontakt/a1/bearbeiten").text)
    privat, mobil, fax = ("Home", "Mobile", "Fax") if sprache == "en" else ("Privat", "Mobil", "Fax")
    assert f["telefon_label"] == [mobil, fax, privat, "Arbeit", "Mobile", ""]
    assert ich.post("/kontakt/a1/bearbeiten", data=f).status_code == 200
    assert pc.etag("a1.vcf") == etag and len(verwaltung.verlauf()) == eintraege


def test_formular_von_vor_dem_umschalten_aendert_nichts(ich, pc, verwaltung):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", *LABELS), neu=True)
    vorher = pc.get(BUCH + "a1.vcf").text
    f = formular(ich.get("/kontakt/a1/bearbeiten").text) | {"beruf": "Chefin"}
    verwaltung.sprache_setzen("de")
    ich.post("/kontakt/a1/bearbeiten", data=f)
    nachher = {z.lower() for z in pc.get(BUCH + "a1.vcf").text.replace("\r\n ", "").splitlines()}
    assert nachher - {z.lower() for z in vorher.splitlines()} == {"title:chefin"}


def test_umschalten_schreibt_keine_daten(ich, pc, verwaltung, store):
    uid = bestuecken(verwaltung, store)
    vorher = (pc.kontakte(), store.zusatz(), store.eintraege(), store.verlauf())
    stand = verwaltung.kontakt(uid["zora"])["stand"]
    ich.post("/sprache", data={"sprache": "de"})
    ich.get("/")
    assert (pc.kontakte(), store.zusatz(), store.eintraege(), store.verlauf()) == vorher
    k = verwaltung.kontakt(uid["zora"])
    assert k["stand"] == stand and [n["label"] for n in k["telefone"]] == ["Mobil", "Arbeit"]
    ich.post("/sprache", data={"sprache": "en"})
    assert verwaltung.kontakt(uid["zora"])["telefone"][0]["label"] == "Mobile"


@pytest.mark.parametrize("sprache", ["en", "de"])
@pytest.mark.parametrize(
    "label, typ", [("Mobil", "CELL"), ("Mobile", "CELL"), ("Home", "HOME"), ("Arbeit", "WORK")]
)
def test_uebliche_labels_aller_sprachen_werden_zum_typ(sprache, label, typ):
    karte = anwenden(None, {"uid": "a", "vorname": "A", "telefone": [{"wert": "1", "label": label}]})
    assert f"TEL;TYPE={typ}:1" in karte and "X-ABLABEL" not in karte


def test_eigenes_label_das_wie_ein_uebliches_heisst_laesst_sich_trotzdem_aendern():
    """`Mobil` als eigenes Label ist ein Text. Wer daraus `Mobile` macht, bekommt auch `Mobile`."""
    karte = vcard("a1", "A", "B", "item1.TEL:1", "item1.X-ABLabel:Mobil")
    assert als_dict(lesen(karte))["telefone"] == [{"wert": "1", "label": "Mobil"}]
    neu = anwenden(karte, {"telefone": [{"wert": "1", "label": "Mobile"}]})
    assert als_dict(lesen(neu))["telefone"] == [{"wert": "1", "label": "Mobile"}]


def test_platzhalter_fuer_fehlende_namen_wechselt_nur_in_der_anzeige(pc, verwaltung):
    namenlos = vcard("a1").replace("FN:Anna Muster", "FN:Ohne Namen").replace("N:Muster;Anna;;;", "N:;;;;")
    pc.put("a1.vcf", namenlos, neu=True)
    assert "FN:Ohne Namen" in pc.get(BUCH + "a1.vcf").text
    assert verwaltung.kontakt("a1")["name"] == "No name"
    pc.put("b2.vcf", namenlos.replace("UID:a1", "UID:b2").replace("FN:Ohne Namen\r\n", ""), neu=True)
    assert "FN:No name" in pc.get(BUCH + "b2.vcf").text
    verwaltung.sprache_setzen("de")
    assert verwaltung.kontakt("b2")["name"] == "Ohne Namen"
    verwaltung.aendern("b2", {"vorname": "Ben"}, None, WER)
    assert verwaltung.kontakt("b2")["name"] == "Ben"


# --- Kreise ---


def test_uebliche_kreise_folgen_der_sprache_ausser_sie_sind_schon_benutzt(verwaltung):
    assert [n for n, _ in verwaltung.kreise()] == ["Family", "Friends", "Work"]
    uid = verwaltung.anlegen({"vorname": "Anna", "kreise": ["Familie", "Chor"]}, WER)
    assert verwaltung.kreise() == [("Familie", 1), ("Friends", 0), ("Work", 0), ("Chor", 1)]
    verwaltung.aendern(uid, {"kreise": ["Work"]}, None, WER)
    verwaltung.sprache_setzen("de")
    assert verwaltung.kreise() == [("Familie", 0), ("Freunde", 0), ("Work", 1)]


def test_kreis_der_in_beiden_sprachen_benutzt_wird_verliert_niemanden(verwaltung):
    verwaltung.anlegen({"vorname": "Anna", "kreise": ["Familie"]}, WER)
    verwaltung.anlegen({"vorname": "Ben", "kreise": ["Family"]}, WER)
    assert verwaltung.kreise()[:2] == [("Family", 1), ("Familie", 1)]


# --- Verlauf ---


def test_wer_im_verlauf_folgt_der_sprache_ausser_bei_eigenen_namen(verwaltung, store):
    for wer in ("Weboberfläche", "KI (OAuth)", "Handy"):
        verwaltung.anlegen({"vorname": "A"}, wer)
    assert [e["wer"] for e in verwaltung.verlauf()] == ["Handy", "AI (OAuth)", "Browser"]
    assert [k["von"] for k in verwaltung.zu_ergaenzen()] == ["Handy", "AI (OAuth)", "Browser"]
    verwaltung.sprache_setzen("de")
    assert [e["wer"] for e in verwaltung.verlauf()] == ["Handy", "KI (OAuth)", "Weboberfläche"]
    assert [e["wer"] for e in store.verlauf()] == ["Handy", "KI (OAuth)", "Weboberfläche"]


# --- Geburtstagskalender ---


def test_umschalten_uebersetzt_die_termine_und_meldet_sie_als_geaendert(ich, pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1990-05-06"), neu=True)
    pc.put("b2.vcf", vcard("b2", "Ben", "Muster"), neu=True)
    ((pfad, termin),) = pc.termine().items()
    assert feld(termin, "SUMMARY") == "Birthday: Anna Muster (1990)"
    marke, *_ = pc.abgleich(KALENDER)
    ich.post("/sprache", data={"sprache": "de"})
    marke, geaendert, weg = pc.abgleich(KALENDER, marke)
    assert (geaendert, weg) == ({pfad}, set())
    assert feld(pc.termine()[pfad], "SUMMARY") == "Geburtstag: Anna Muster (1990)"
    ich.post("/sprache", data={"sprache": "de"})
    for _ in range(10):
        text = pc.get(BUCH + "a1.vcf").text
        pc.put("a1.vcf", text, etag=pc.etag("a1.vcf"))
    assert pc.abgleich(KALENDER, marke)[1:] == (set(), set()) and len(pc.termine()) == 1


def test_aelterer_kalender_wird_beim_start_uebersetzt(tmp_path, store, pc, verwaltung):
    from peoplebase.dav import Dav

    verwaltung.sprache_setzen("de")
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1990-05-06"), neu=True)
    with store.db() as db:
        db.execute("DROP TABLE einstellung")  # so sah die Datenbank vorher aus
    Dav(tmp_path, Store(tmp_path))
    (termin,) = pc.termine().values()
    assert feld(termin, "SUMMARY") == "Birthday: Anna Muster (1990)"


def test_namen_von_adressbuch_und_kalender_bei_neuer_installation(pc, verwaltung):
    def namen():
        antwort = pc.propfind("/ich/", "1", "<D:displayname/>").text
        return set(re.findall("<displayname>(.+?)</displayname>", antwort))

    assert namen() == {"Contacts", "Birthdays"}
    verwaltung.sprache_setzen("de")
    assert namen() == {"Contacts", "Birthdays"}  # vorhandene behalten ihren Namen


# --- KI ---


def test_beschreibungen_fuer_die_ki_sind_immer_englisch(server, store):
    import asyncio

    from test_mcp import ki, verbunden

    schluessel = store.schluessel_anlegen("Assistent", "api")

    async def los():
        async with verbunden(server, schluessel) as client:
            werkzeuge = [t.model_dump(mode="json") for t in (await client.list_tools()).tools]
            return client.instructions, werkzeuge

    def beschreibungen(knoten):
        if isinstance(knoten, dict):
            eigene = [knoten["description"]] if isinstance(knoten.get("description"), str) else []
            return eigene + [b for w in knoten.values() for b in beschreibungen(w)]
        return [b for w in knoten for b in beschreibungen(w)] if isinstance(knoten, list) else []

    englisch = asyncio.run(los())
    texte = [englisch[0], *beschreibungen(englisch[1])]
    assert len(texte) > 40 and "Personal address book" in texte[0]
    deutsch = {*"der die das und oder nicht ist ein eine mit von für zum über alle nur".split()} - {
        "die",
        "von",
    }
    for text in texte:
        assert not set(re.findall(r"\w+", text.lower())) & deutsch, text
    frage = ("kontakt_lesen", {"uid": "gibtsnicht"})
    assert "That contact doesn’t exist." in ki(server, schluessel, frage)[0]
    store.sprache_setzen("de")
    assert asyncio.run(los()) == englisch
    assert "Diesen Kontakt gibt es nicht." in ki(server, schluessel, frage)[0]


# --- Im Browser ---


def test_texte_aus_javascript_folgen_der_sprache(server, verwaltung, store):
    from playwright.sync_api import expect, sync_playwright

    anna = verwaltung.anlegen({"vorname": "Anna", "geschlecht": "w"}, WER)
    ben = verwaltung.anlegen({"vorname": "Ben", "geschlecht": "m"}, WER)
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        kontext = browser.new_context(base_url=server, permissions=["clipboard-write"], locale="de-DE")
        seite = kontext.new_page()
        seite.goto("/anmelden")

        def pruefen(verbindung, aendern, kopieren, kopiert, rolle):
            seite.goto(f"/kontakt/{anna}")
            seite.locator("[data-feld=notiz]").click()
            assert seite.locator(".eingabe").get_attribute("aria-label") == aendern
            kontext.set_offline(True)
            seite.locator(".eingabe").fill("x")
            seite.keyboard.press("Control+Enter")
            expect(seite.locator(".fehler")).to_have_text(verbindung)
            kontext.set_offline(False)
            seite.goto(f"/netz?person={anna}")
            expect(seite.locator(".rolle:not(:empty)")).to_have_text(rolle)
            seite.goto("/zugaenge")
            taste = seite.locator("[data-kopieren]").first
            expect(taste).to_have_text(kopieren)
            taste.click()
            expect(taste).to_have_text(kopiert)
            expect(taste).to_have_text(kopieren)

        pruefen(
            "No connection. What you typed is still here.",
            "Something you want to remember",
            "Copy",
            "Copied",
            "Son",
        )
        seite.locator("button", has_text="Deutsch").click()
        expect(seite.locator("h1")).to_have_text("Geräte und KI")
        pruefen(
            "Keine Verbindung. Deine Eingabe steht noch hier.",
            "Etwas, das du dir merken willst",
            "Kopieren",
            "Kopiert",
            "Sohn",
        )
        browser.close()


# --- Datumsangaben ---


@pytest.mark.parametrize("sprache", ["en", "de"])
@pytest.mark.parametrize(
    "eingabe, iso",
    [
        ("2014", "2014"),
        ("9.2014", "2014-09"),
        ("9/2014", "2014-09"),
        ("2014-09", "2014-09"),
        ("Sep 2014", "2014-09"),
        ("Sept. 2014", "2014-09"),
        ("September 2014", "2014-09"),
        ("march 2014", "2014-03"),
        ("März 2014", "2014-03"),
        ("Mär 2014", "2014-03"),
        ("Mai 2014", "2014-05"),
        ("May 2014", "2014-05"),
        ("Dez 2014", "2014-12"),
        ("1 September 2014", "2014-09-01"),
        ("1. September 2014", "2014-09-01"),
        ("1st September 2014", "2014-09-01"),
        ("1 Sep 2014", "2014-09-01"),
        ("September 1, 2014", "2014-09-01"),
        ("1.9.2014", "2014-09-01"),
        ("1. 9. 2014", "2014-09-01"),
        ("1/9/2014", "2014-09-01"),
        ("2014-09-01", "2014-09-01"),
    ],
)
def test_datum_in_beiden_schreibweisen(sprache, eingabe, iso):
    assert als_iso(eingabe) == iso


@pytest.mark.parametrize("sprache", ["en", "de"])
@pytest.mark.parametrize("eingabe", ["9/13/2014", "Ju 2014", "Jux 2014", "Ma 2014", "31 Feb 2014", "1 2014"])
def test_unklares_datum_wird_nicht_geraten(sprache, eingabe):
    with pytest.raises(Ungueltig):
        als_iso(eingabe)


@pytest.mark.parametrize("kuerzel", spr.KATALOGE)
def test_angezeigtes_datum_gilt_in_jeder_sprache_als_eingabe(kuerzel):
    for iso in ("2014", *(f"2014-{m:02}" for m in range(1, 13)), *(f"2014-{m:02}-01" for m in range(1, 13))):
        spr.waehlen(kuerzel)
        text = als_text(iso)
        for andere in spr.KATALOGE:
            spr.waehlen(andere)
            assert als_iso(text) == iso


def test_datum_auf_englisch():
    assert [als_text(d) for d in ("2014-09-01", "2014-09", "--05-06")] == [
        "1 September 2014",
        "September 2014",
        "6 May",
    ]


def test_netz_bildet_englische_saetze(server, verwaltung):
    from playwright.sync_api import expect, sync_playwright

    ben = verwaltung.anlegen({"vorname": "Ben"}, "Test")
    anna = verwaltung.anlegen({"vorname": "Anna", "geschlecht": "w"}, "Test")
    verwaltung.beziehung_setzen(ben, "freund", anna, "Test")
    with sync_playwright() as p:
        seite = p.chromium.launch().new_page(base_url=server, viewport={"width": 1280, "height": 850})
        seite.goto("/anmelden")
        seite.goto(f"/netz?person={anna}")
        seite.locator("svg#netz [aria-label='Connect']").click()
        expect(seite.locator("#netzfrage")).to_contain_text("Who belongs to Anna?")
        seite.locator("svg#netz a[aria-label^='Ben']").click()
        paar = seite.locator("#netzpaar")
        expect(paar).to_contain_text("Directly connected.")
        expect(paar.locator("option")).to_contain_text(["Anna is the mother of Ben"])
        paar.locator("select").select_option("elternteil")
        expect(paar.locator(".umgekehrt")).to_have_text("Ben is the child of Anna.")
