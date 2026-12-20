import pytest
from helpers import feld, vcard

from peoplebase.vcard import Ungueltig, als_dict, anwenden, lesen

VOM_HANDY = vcard(
    "a1",
    "Anna",
    "Muster",
    "item1.TEL:+49 111",
    "item1.X-ABLabel:Garten",
    "TEL;TYPE=CELL:+49 222",
    "EMAIL;TYPE=WORK:anna@example.org",
    "ADR;TYPE=HOME:;;Weg 1;Aachen;;52062;Deutschland",
    "NICKNAME:Anni",
    "ORG:Beispiel GmbH",
    "TITLE:Tischlerin",
    "BDAY:1990-05-06",
    "X-SONDER;X-A=b:bleibt\\, genau so",
)


def test_liest_alle_felder():
    assert als_dict(lesen(VOM_HANDY)) == {
        "uid": "a1",
        "name": "Anna Muster",
        "vorname": "Anna",
        "zweiter_vorname": "",
        "nachname": "Muster",
        "spitzname": "Anni",
        "firma": "Beispiel GmbH",
        "beruf": "Tischlerin",
        "geburtstag": "1990-05-06",
        "notiz": "",
        "kreise": [],
        "kontaktwege": [],
        "telefone": [{"wert": "+49 111", "label": "Garten"}, {"wert": "+49 222", "label": "Mobil"}],
        "emails": [{"wert": "anna@example.org", "label": "Arbeit"}],
        "adressen": [
            {
                "strasse": "Weg 1",
                "plz": "52062",
                "ort": "Aachen",
                "postfach": "",
                "zusatz": "",
                "region": "",
                "land": "Deutschland",
                "label": "Privat",
            }
        ],
        "foto": False,
    }


def test_neue_karte_enthaelt_was_angegeben_wurde():
    angaben = {
        "vorname": "Otto",
        "zweiter_vorname": "Karl",
        "nachname": "Beispiel; Sohn",
        "geburtstag": "--05-06",
        "telefone": [{"wert": "1", "label": "Mobil"}, {"wert": "2", "label": "Ferienhaus"}],
        "adressen": [{"strasse": "Weg 1, Hof", "plz": "1", "ort": "X", "label": "Arbeit"}],
    }
    text = anwenden(None, {"uid": "neu", **angaben})
    d = als_dict(lesen(text))
    assert d["uid"] == "neu" and d["name"] == "Otto Karl Beispiel; Sohn"
    assert d["geburtstag"] == "--05-06" and d["telefone"] == angaben["telefone"]
    assert d["adressen"][0]["strasse"] == "Weg 1, Hof" and d["adressen"][0]["label"] == "Arbeit"


def test_aendern_laesst_alles_andere_unberuehrt():
    neu = anwenden(VOM_HANDY, {"beruf": "Meisterin"})
    davor = {z.lower() for z in VOM_HANDY.splitlines()}
    danach = {z.lower() for z in neu.splitlines()}
    assert davor - danach == {"title:tischlerin"}
    assert danach - davor == {"title:meisterin"}


def test_nummer_hinzufuegen_und_umsortieren_behaelt_labels():
    alt = als_dict(lesen(VOM_HANDY))["telefone"]
    neu = [{"wert": "+49 333", "label": "Büro Köln"}, alt[1], alt[0]]
    assert als_dict(lesen(anwenden(VOM_HANDY, {"telefone": neu})))["telefone"] == neu


def test_nummer_entfernen_entfernt_auch_ihr_label():
    neu = anwenden(VOM_HANDY, {"telefone": []})
    assert "Garten" not in neu and als_dict(lesen(neu))["telefone"] == []
    assert "anna@example.org" in neu


def test_label_aendern():
    neu = anwenden(
        VOM_HANDY,
        {"telefone": [{"wert": "+49 111", "label": "Arbeit"}, {"wert": "+49 222", "label": "Boot"}]},
    )
    assert als_dict(lesen(neu))["telefone"] == [
        {"wert": "+49 111", "label": "Arbeit"},
        {"wert": "+49 222", "label": "Boot"},
    ]


def test_leerer_wert_entfernt_das_feld():
    neu = anwenden(VOM_HANDY, {"geburtstag": "", "spitzname": "", "firma": ""})
    assert feld(neu, "BDAY") is None and feld(neu, "NICKNAME") is None and feld(neu, "ORG") is None


def test_name_aendern_aendert_auch_den_anzeigenamen():
    assert als_dict(lesen(anwenden(VOM_HANDY, {"nachname": "Neu"})))["name"] == "Anna Neu"


@pytest.mark.parametrize(
    "felder",
    [
        {"vorname": "", "nachname": "", "firma": ""},
        {"geburtstag": "6.5.1990"},
        {"geburtstag": "1990-02-30"},
        {"telefone": [{"wert": "1\nEMAIL:boese@example.org"}]},
        {"telefone": [{"wert": ""}]},
        {"vorname": "A\r\nX:1"},
        {"unbekannt": "x"},
    ],
)
def test_unsinn_wird_abgelehnt(felder):
    with pytest.raises(Ungueltig):
        anwenden(VOM_HANDY, felder)


def test_apple_labels_werden_lesbar():
    karte = vcard("a1", "A", "B", "item1.TEL:1", "item1.X-ABLabel:_$!<Mobile>!$_")
    assert als_dict(lesen(karte))["telefone"] == [{"wert": "1", "label": "Mobil"}]
