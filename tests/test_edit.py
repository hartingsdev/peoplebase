"""Alle Angaben eines Kontakts im Browser bearbeiten."""

import base64
import io

import pytest
from helpers import BUCH, feld, formular, vcard
from PIL import Image

VOLL = vcard(
    "a1",
    "Anna",
    "Muster",
    "item1.TEL:+49 111",
    "item1.X-ABLabel:Garten",
    "TEL;TYPE=CELL:+49 222",
    "EMAIL;TYPE=WORK:anna@example.org",
    "ADR;TYPE=HOME:Postfach 9;c/o Otto;Weg 1\\nHinterhaus;Aachen;NRW;52062;Deutschland",
    "NICKNAME:Anni",
    "ORG:Beispiel GmbH",
    "TITLE:Tischlerin",
    "BDAY:1990-05-06",
    "NOTE:\\nerste Zeile\\nzweite",
    "X-SONDER;X-A=b:bleibt;genau,so",
)


@pytest.fixture
def anna(pc):
    pc.put("a1.vcf", VOLL, neu=True)
    return "/kontakt/a1"


def bild(breite=2000, hoehe=1000, art="JPEG", exif=None):
    ziel = io.BytesIO()
    Image.new("RGB", (breite, hoehe), "red").save(ziel, art, **({"exif": exif} if exif else {}))
    return ziel.getvalue()


def test_oeffnen_und_speichern_aendert_nichts(ich, anna, pc, verwaltung):
    etag, eintraege = pc.etag("a1.vcf"), len(verwaltung.verlauf())
    antwort = ich.post(anna + "/bearbeiten", data=formular(ich.get(anna + "/bearbeiten").text))
    assert antwort.status_code == 200 and antwort.url.path == anna
    assert pc.etag("a1.vcf") == etag and len(verwaltung.verlauf()) == eintraege


def test_alle_felder_lassen_sich_aendern(ich, anna, verwaltung, pc):
    f = formular(ich.get(anna + "/bearbeiten").text)
    f |= {
        "vorname": "Änne",
        "zweiter_vorname": "Maria",
        "nachname": "Neu",
        "spitzname": "Än",
        "firma": "Neu AG",
        "beruf": "Chefin",
        "tag": "29",
        "monat": "2",
        "jahr": "",
        "telefon_wert": ["+49 222", "+49 333", ""],
        "telefon_label": ["Mobil", "Boot", "Arbeit"],
        "email_wert": ["neu@example.org"],
        "email_label": ["Privat"],
        "adresse_strasse": ["Neue Straße 2", ""],
        "adresse_plz": ["1010", ""],
        "adresse_ort": ["Wien", ""],
        "adresse_land": ["Österreich", ""],
        "adresse_region": ["", ""],
        "adresse_postfach": ["", ""],
        "adresse_zusatz": ["", ""],
        "adresse_label": ["Arbeit", "Privat"],
        "notiz": "neu",
        "kennengelernt": "Chor",
        "geschlecht": "w",
        "verstorben": "ja",
    }
    assert ich.post(anna + "/bearbeiten", data=f).status_code == 200
    k = verwaltung.kontakt("a1")
    assert (k["name"], k["spitzname"], k["firma"], k["beruf"]) == ("Änne Maria Neu", "Än", "Neu AG", "Chefin")
    assert k["geburtstag"] == "--02-29"
    assert k["telefone"] == [{"wert": "+49 222", "label": "Mobil"}, {"wert": "+49 333", "label": "Boot"}]
    assert k["emails"] == [{"wert": "neu@example.org", "label": "Privat"}]
    (a,) = k["adressen"]
    assert (a["strasse"], a["plz"], a["ort"], a["land"], a["label"]) == (
        "Neue Straße 2",
        "1010",
        "Wien",
        "Österreich",
        "Arbeit",
    )
    assert (k["notiz"], k["kennengelernt"], k["geschlecht"], k["verstorben"]) == ("neu", "Chor", "w", True)
    assert "X-SONDER;X-A=b:bleibt;genau,so" in pc.get(BUCH + "a1.vcf").text


def test_felder_leeren(ich, anna, verwaltung, pc):
    f = formular(ich.get(anna + "/bearbeiten").text)
    ich.post(anna + "/bearbeiten", data={"stand": f["stand"], "vorname": "Anna"})
    k = verwaltung.kontakt("a1")
    assert k["name"] == "Anna"
    assert not any(k[f] for f in ("telefone", "emails", "adressen", "geburtstag", "firma", "notiz"))
    assert pc.termine() == {}


@pytest.mark.parametrize(
    "fehler",
    [
        {"vorname": "", "nachname": "", "firma": ""},
        {"tag": "31", "monat": "2"},
        {"tag": "6", "monat": ""},
        {"tag": "6", "monat": "5", "jahr": "90"},
        {"tag": "x", "monat": "5"},
    ],
)
def test_fehler_behaelt_die_eingabe_und_speichert_nichts(ich, anna, pc, fehler):
    etag = pc.etag("a1.vcf")
    f = formular(ich.get(anna + "/bearbeiten").text) | {"beruf": "Meine Eingabe"} | fehler
    antwort = ich.post(anna + "/bearbeiten", data=f)
    assert antwort.status_code == 400 and 'role="alert"' in antwort.text
    wieder = formular(antwort.text)
    assert wieder["beruf"] == ["Meine Eingabe"]
    assert wieder["tag"] == [f["tag"]] if isinstance(f["tag"], str) else f["tag"]
    assert pc.etag("a1.vcf") == etag


def test_gleichzeitige_aenderung_zeigt_beide_staende_und_verliert_nichts(ich, anna, verwaltung):
    f = formular(ich.get(anna + "/bearbeiten").text)
    verwaltung.aendern("a1", {"beruf": "Vom Handy", "telefone": [{"wert": "999"}]}, None, "Handy")
    antwort = ich.post(anna + "/bearbeiten", data=f | {"beruf": "Aus dem Browser"})
    assert antwort.status_code == 409
    assert formular(antwort.text)["beruf"] == ["Aus dem Browser"]
    assert "Vom Handy" in antwort.text and "999" in antwort.text
    assert verwaltung.kontakt("a1")["beruf"] == "Vom Handy"
    # Erst bewusstes erneutes Speichern ersetzt den anderen Stand.
    ich.post(anna + "/bearbeiten", data=formular(antwort.text))
    assert verwaltung.kontakt("a1")["beruf"] == "Aus dem Browser"


def test_neuen_kontakt_anlegen(ich, verwaltung, pc):
    f = formular(ich.get("/neu").text)
    assert ich.post("/neu", data=f).status_code == 400
    assert verwaltung.liste() == []
    antwort = ich.post(
        "/neu",
        data=f | {"vorname": "Ben", "telefon_wert": "1", "telefon_label": "Mobil", "kennengelernt": "Chor"},
    )
    (k,) = verwaltung.liste()
    assert antwort.url.path == "/kontakt/" + k["uid"] and "Ben" in antwort.text
    assert feld(*pc.kontakte().values(), "TEL") == "1" and k["kennengelernt"] == "Chor"


def test_loeschen_und_hinweis_auf_den_verlauf(ich, anna, verwaltung):
    antwort = ich.post(anna + "/loeschen")
    assert antwort.url.path == "/menschen" and "Anna Muster" in antwort.text and "/verlauf" in antwort.text
    assert verwaltung.liste() == []
    assert "Anna Muster" not in ich.get("/menschen").text  # der Hinweis erscheint nur einmal


# --- Foto ---


def test_foto_wird_verkleinert_und_kommt_auf_den_geraeten_an(ich, anna, pc, verwaltung):
    exif = Image.Exif()
    exif[0x010E] = "geheimer Ort"
    antwort = ich.post(anna + "/foto", files={"foto": ("a.jpg", bild(exif=exif), "image/jpeg")})
    assert antwort.status_code == 200
    inhalt = verwaltung.foto("a1")
    with Image.open(io.BytesIO(inhalt)) as b:
        assert b.format == "JPEG" and max(b.size) <= 720 and b.size[0] == 2 * b.size[1]
    assert b"geheimer Ort" not in inhalt
    zeile = feld(pc.get(BUCH + "a1.vcf").text.replace("\r\n ", ""), "PHOTO")
    assert base64.b64decode(zeile) == inhalt


def test_foto_steht_richtig_herum(ich, anna, verwaltung):
    exif = Image.Exif()
    exif[0x0112] = 6  # um 90 Grad gedreht aufgenommen
    ich.post(anna + "/foto", files={"foto": ("a.jpg", bild(400, 200, exif=exif), "image/jpeg")})
    with Image.open(io.BytesIO(verwaltung.foto("a1"))) as b:
        assert b.size == (200, 400)


def test_foto_entfernen(ich, anna, verwaltung, pc):
    ich.post(anna + "/foto", files={"foto": ("a.png", bild(art="PNG"), "image/png")})
    assert verwaltung.foto("a1")
    ich.post(anna + "/foto", data={"entfernen": "ja"})
    assert verwaltung.foto("a1") is None
    assert "Garten" in pc.get(BUCH + "a1.vcf").text


@pytest.mark.parametrize("inhalt", [b"", b"kein Bild", b"\xff\xd8\xff kaputt", b"<svg onload=alert(1)>"])
def test_was_kein_bild_ist_wird_abgelehnt(ich, anna, verwaltung, inhalt):
    antwort = ich.post(anna + "/foto", files={"foto": ("a.jpg", inhalt, "image/jpeg")})
    assert antwort.status_code == 400 and verwaltung.foto("a1") is None


# --- Im echten Browser ---


def test_weitere_zeilen_im_browser(server, anna, verwaltung):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        seite = browser.new_page()
        fehler = []
        seite.on("console", lambda m: fehler.append(m.text) if m.type == "error" else None)
        seite.goto(server + "/anmelden")
        seite.goto(server + anna + "/bearbeiten")
        vorher = seite.locator("[name=telefon_wert]").count()
        seite.locator("[data-mehr=telefon]").click()
        assert seite.locator("[name=telefon_wert]").count() == vorher + 1
        seite.locator("[name=telefon_wert]").last.fill("+49 444")
        seite.locator("[name=telefon_label]").last.fill("Boot")
        seite.locator("[data-weg]").first.click()  # die erste Telefonnummer
        seite.locator("#kontaktformular button[type=submit]").first.click()
        seite.wait_for_url(server + anna)
        browser.close()
    assert fehler == []
    assert [t["wert"] for t in verwaltung.kontakt("a1")["telefone"]] == ["+49 222", "+49 444"]
