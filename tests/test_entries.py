"""Weitere Angaben: Essen, Todestag, Kennenlernen, Kontaktwege und Einträge aller Art."""

import io
import json
import sqlite3
import zipfile

import pytest
from helpers import BUCH, feld, formular, vcard

from peoplebase.dates import als_iso, als_text
from peoplebase.dav import Konflikt
from peoplebase.service import NichtGefunden
from peoplebase.store import Store
from peoplebase.vcard import Ungueltig

WER = "Test"


@pytest.fixture
def anna(verwaltung):
    return verwaltung.anlegen({"vorname": "Anna"}, WER)


# --- Ungenaue Datumsangaben ---


@pytest.mark.parametrize(
    "eingabe, iso, text",
    [
        ("2014", "2014", "2014"),
        ("9.2014", "2014-09", "September 2014"),
        ("9/2014", "2014-09", "September 2014"),
        ("September 2014", "2014-09", "September 2014"),
        ("1.9.2014", "2014-09-01", "1. September 2014"),
        ("1. September 2014", "2014-09-01", "1. September 2014"),
        ("2014-09-01", "2014-09-01", "1. September 2014"),
        ("2014-09", "2014-09", "September 2014"),
        ("", "", ""),
    ],
)
def test_datum_so_genau_wie_bekannt(eingabe, iso, text):
    assert als_iso(eingabe) == iso and als_text(iso) == text
    assert als_iso(text) == iso  # was angezeigt wird, lässt sich auch wieder eingeben


@pytest.mark.parametrize("eingabe", ["irgendwann", "31.2.2014", "13.2014", "14", "0001", "1.9."])
def test_unverstaendliches_datum(eingabe):
    with pytest.raises(Ungueltig):
        als_iso(eingabe)


# --- Einzelne Angaben ---


def test_neue_angaben_speichern(verwaltung, anna):
    ben = verwaltung.anlegen({"vorname": "Ben"}, WER)
    neu = {
        "essen": "vegetarisch\nkeine Nüsse",
        "kennengelernt_am": "9.2014",
        "kennengelernt_ort": "Aachen",
        "kennengelernt_ueber": ben,
        "todestag": "1.3.2024",
    }
    k = verwaltung.aendern(anna, neu, None, WER)
    assert (k["essen"], k["kennengelernt_am"], k["kennengelernt_ort"]) == (
        "vegetarisch\nkeine Nüsse",
        "2014-09",
        "Aachen",
    )
    assert k["kennengelernt_ueber"] == ben and k["ueber_name"] == "Ben"
    assert k["todestag"] == "2024-03-01" and k["verstorben"] is True
    verwaltung.loeschen(ben, WER)
    assert verwaltung.kontakt(anna)["ueber_name"] == ""


def test_ueber_wen_muss_eine_andere_vorhandene_person_sein(verwaltung, anna):
    for wer in (anna, "gibtsnicht"):
        with pytest.raises(Ungueltig):
            verwaltung.aendern(anna, {"kennengelernt_ueber": wer}, None, WER)


def test_wer_ort_oder_vermittler_hat_muss_nicht_mehr_ergaenzt_werden(verwaltung, anna):
    assert len(verwaltung.zu_ergaenzen()) == 1
    verwaltung.aendern(anna, {"kennengelernt_ort": "Aachen"}, None, WER)
    assert verwaltung.zu_ergaenzen() == []


def test_aelterer_datenbestand_bekommt_alle_neuen_spalten(tmp_path):
    db = sqlite3.connect(tmp_path / "peoplebase.sqlite")
    db.execute("CREATE TABLE zusatz (uid TEXT PRIMARY KEY, kennengelernt TEXT NOT NULL DEFAULT '')")
    db.execute("INSERT INTO zusatz VALUES ('a', 'Chor')")
    db.commit()
    db.close()
    angaben = Store(tmp_path).zusatz()["a"]
    assert angaben["kennengelernt"] == "Chor" and angaben["essen"] == "" and angaben["verstorben"] is False


# --- Kontaktwege ---


def test_kontaktwege_aus_der_vcard_und_zurueck(pc, verwaltung):
    zeilen = (
        "URL:https://anna.example",
        "item1.URL:https://t.me/anna",
        "item1.X-ABLabel:Telegram",
        "IMPP;X-SERVICE-TYPE=Signal:signal:+49 111",
        "IMPP:xmpp:anna@example.org",
    )
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", *zeilen), neu=True)
    wege = verwaltung.kontakt("a1")["kontaktwege"]
    assert wege == [
        {"wert": "https://anna.example", "label": ""},
        {"wert": "https://t.me/anna", "label": "Telegram"},
        {"wert": "+49 111", "label": "Signal"},
        {"wert": "anna@example.org", "label": "Xmpp"},
    ]
    verwaltung.aendern("a1", {"kontaktwege": [*wege, {"wert": "@anna", "label": "Threema"}]}, None, WER)
    text = pc.get(BUCH + "a1.vcf").text
    assert all(z in text.replace("X-ABLABEL", "X-ABLabel") for z in zeilen)
    assert verwaltung.kontakt("a1")["kontaktwege"][-1] == {"wert": "@anna", "label": "Threema"}
    verwaltung.aendern("a1", {"kontaktwege": wege[1:2]}, None, WER)
    text = pc.get(BUCH + "a1.vcf").text
    assert feld(text, "IMPP") is None and feld(text, "URL") == "https://t.me/anna"


def test_kontaktweg_ohne_adresse_braucht_einen_namen(verwaltung, anna):
    with pytest.raises(Ungueltig):
        verwaltung.aendern(anna, {"kontaktwege": [{"wert": "@anna", "label": ""}]}, None, WER)
    k = verwaltung.aendern(anna, {"kontaktwege": [{"wert": "anna.example/blog", "label": ""}]}, None, WER)
    assert k["kontaktwege"] == [{"wert": "https://anna.example/blog", "label": ""}]


# --- Einträge ---


def eintraege(v, uid, art):
    return v.kontakt(uid)["eintraege"][art]


def test_eintraege_aller_arten(verwaltung, anna):
    verwaltung.eintrag_setzen(anna, "notiz", {"text": "Mag Tee", "datum": "19.12.2026"}, WER)
    verwaltung.eintrag_setzen(anna, "ereignis", {"titel": "Umzug nach Köln", "datum": "2020"}, WER)
    verwaltung.eintrag_setzen(anna, "geschenk", {"titel": "Buch", "wert": "20 €", "erledigt": True}, WER)
    verwaltung.eintrag_setzen(anna, "haustier", {"titel": "Bello", "wert": "Hund"}, WER)
    verwaltung.eintrag_setzen(anna, "link", {"titel": "Immich", "wert": "https://fotos.example/p/1"}, WER)
    (n,) = eintraege(verwaltung, anna, "notiz")
    assert (n["text"], n["datum"]) == ("Mag Tee", "2026-12-19")
    (g,) = eintraege(verwaltung, anna, "geschenk")
    assert (g["titel"], g["wert"], g["erledigt"]) == ("Buch", "20 €", True)
    assert eintraege(verwaltung, anna, "haustier")[0]["wert"] == "Hund"
    assert eintraege(verwaltung, anna, "link")[0]["titel"] == "Immich"


def test_neue_notiz_bekommt_das_heutige_datum_das_neueste_steht_oben(verwaltung, anna):
    verwaltung.eintrag_setzen(anna, "notiz", {"text": "alt", "datum": "2020"}, WER)
    verwaltung.eintrag_setzen(anna, "notiz", {"text": "neu"}, WER)
    verwaltung.eintrag_setzen(anna, "notiz", {"text": "auch neu"}, WER)
    liste = eintraege(verwaltung, anna, "notiz")
    assert [n["text"] for n in liste] == ["auch neu", "neu", "alt"]
    assert len(liste[0]["datum"]) == 10


def test_eintrag_aendern_nur_mit_passendem_stand(verwaltung, anna):
    verwaltung.eintrag_setzen(anna, "ereignis", {"titel": "Umzug"}, WER)
    (e,) = eintraege(verwaltung, anna, "ereignis")
    neu = {"titel": "Umzug nach Köln", "datum": "2020"}
    verwaltung.eintrag_setzen(anna, "ereignis", neu, WER, nummer=e["id"], stand=e["stand"])
    assert eintraege(verwaltung, anna, "ereignis")[0]["titel"] == "Umzug nach Köln"
    with pytest.raises(Konflikt):
        verwaltung.eintrag_setzen(anna, "ereignis", {"titel": "x"}, WER, nummer=e["id"], stand=e["stand"])


@pytest.mark.parametrize(
    "art, angaben",
    [
        ("quatsch", {"titel": "x"}),
        ("notiz", {"text": " "}),
        ("ereignis", {"titel": ""}),
        ("ereignis", {"titel": "a\nb"}),
        ("link", {"titel": "Böse", "wert": "javascript:alert(1)"}),
        ("link", {"titel": "Leer", "wert": ""}),
        ("haustier", {"titel": "Bello", "unbekannt": "x"}),
        ("geschenk", {"titel": "Buch", "datum": "morgen"}),
    ],
)
def test_ungueltige_eintraege(verwaltung, anna, art, angaben):
    with pytest.raises(Ungueltig):
        verwaltung.eintrag_setzen(anna, art, angaben, WER)
    assert not any(verwaltung.kontakt(anna)["eintraege"].values())


def test_eintrag_gehoert_zu_seiner_person(verwaltung, anna):
    ben = verwaltung.anlegen({"vorname": "Ben"}, WER)
    verwaltung.eintrag_setzen(anna, "haustier", {"titel": "Bello"}, WER)
    nummer = eintraege(verwaltung, anna, "haustier")[0]["id"]
    with pytest.raises(NichtGefunden):
        verwaltung.eintrag_setzen(ben, "haustier", {"titel": "Rex"}, WER, nummer=nummer)
    with pytest.raises(NichtGefunden):
        verwaltung.eintrag_entfernen(ben, nummer, WER)
    with pytest.raises(NichtGefunden):
        verwaltung.eintrag_setzen("gibtsnicht", "haustier", {"titel": "Rex"}, WER)


def test_eintraege_lassen_sich_zuruecknehmen(verwaltung, anna):
    def letzte():
        return verwaltung.verlauf(anna)[0]

    verwaltung.eintrag_setzen(anna, "haustier", {"titel": "Bello"}, WER)
    e = eintraege(verwaltung, anna, "haustier")[0]
    assert letzte()["text"] == "Haustier hinzugefügt: Bello"
    verwaltung.eintrag_setzen(anna, "haustier", {"titel": "Rex"}, WER, nummer=e["id"])
    assert letzte()["text"] == "Haustier geändert: Rex"
    verwaltung.wiederherstellen(letzte()["id"], WER)
    assert eintraege(verwaltung, anna, "haustier")[0]["titel"] == "Bello"
    verwaltung.eintrag_entfernen(anna, e["id"], WER)
    assert letzte()["text"] == "Haustier entfernt: Bello"
    verwaltung.wiederherstellen(letzte()["id"], WER)
    assert eintraege(verwaltung, anna, "haustier")[0]["titel"] == "Bello"
    verwaltung.loeschen(anna, WER)
    verwaltung.wiederherstellen(letzte()["id"], WER)
    assert eintraege(verwaltung, anna, "haustier")[0]["titel"] == "Bello"


def test_unveraenderter_eintrag_hinterlaesst_keinen_verlauf(verwaltung, anna):
    verwaltung.eintrag_setzen(anna, "haustier", {"titel": "Bello"}, WER)
    e, vorher = eintraege(verwaltung, anna, "haustier")[0], len(verwaltung.verlauf())
    verwaltung.eintrag_setzen(anna, "haustier", {"titel": "Bello"}, WER, nummer=e["id"], stand=e["stand"])
    assert len(verwaltung.verlauf()) == vorher


def test_suche_und_export_kennen_die_neuen_angaben(verwaltung, anna):
    verwaltung.aendern(anna, {"essen": "vegetarisch"}, None, WER)
    verwaltung.eintrag_setzen(anna, "haustier", {"titel": "Bello"}, WER)
    assert len(verwaltung.liste("bello")) == len(verwaltung.liste("vegetar")) == 1
    with zipfile.ZipFile(io.BytesIO(verwaltung.export())) as z:
        (k,) = json.loads(z.read("kontakte.json"))["kontakte"]
    assert k["essen"] == "vegetarisch" and k["eintraege"]["haustier"][0]["titel"] == "Bello"


# --- Im Browser ---


def test_eintrag_ueber_die_seite(ich, verwaltung, anna):
    pfad = f"/kontakt/{anna}"
    antwort = ich.post(pfad + "/eintrag", data={"art": "geschenk", "titel": "<b>Buch</b>", "wert": "20 €"})
    assert antwort.url.path == pfad and "&lt;b&gt;Buch" in antwort.text and "<b>Buch" not in antwort.text
    (e,) = eintraege(verwaltung, anna, "geschenk")
    angaben = {"art": "geschenk", "titel": "Buch", "erledigt": "ja", "nummer": e["id"], "stand": e["stand"]}
    ich.post(pfad + "/eintrag", data=angaben)
    assert eintraege(verwaltung, anna, "geschenk")[0]["erledigt"] is True
    ich.post(pfad + f"/eintrag/{e['id']}/entfernen")
    assert eintraege(verwaltung, anna, "geschenk") == []


def test_fehler_als_ausschnitt_ist_reiner_text(ich, anna):
    kopf = {"X-Teil": "person"}
    antwort = ich.post(f"/kontakt/{anna}/eintrag", data={"art": "ereignis", "titel": ""}, headers=kopf)
    assert antwort.status_code == 400 and "<" not in antwort.text


def test_neue_angaben_im_formular(ich, verwaltung, anna):
    ben = verwaltung.anlegen({"vorname": "Ben"}, WER)
    f = formular(ich.get(f"/kontakt/{anna}/bearbeiten").text) | {
        "kennengelernt_am": "September 2014",
        "kennengelernt_ort": "Aachen",
        "kennengelernt_ueber": ben,
        "essen": "vegan",
        "todestag": "1.3.2024",
        "kontaktweg_wert": ["@anna"],
        "kontaktweg_label": ["Signal"],
    }
    assert ich.post(f"/kontakt/{anna}/bearbeiten", data=f).status_code == 200
    k = verwaltung.kontakt(anna)
    assert (k["kennengelernt_am"], k["kennengelernt_ueber"], k["essen"]) == ("2014-09", ben, "vegan")
    assert k["todestag"] == "2024-03-01" and k["kontaktwege"] == [{"wert": "@anna", "label": "Signal"}]
    vorher = len(verwaltung.verlauf())
    ich.post(f"/kontakt/{anna}/bearbeiten", data=formular(ich.get(f"/kontakt/{anna}/bearbeiten").text))
    assert len(verwaltung.verlauf()) == vorher
    antwort = ich.post(
        f"/kontakt/{anna}/bearbeiten",
        data=f | {"stand": verwaltung.kontakt(anna)["stand"], "todestag": "bald"},
    )
    assert antwort.status_code == 400 and formular(antwort.text)["todestag"] == ["bald"]


def test_konflikt_nennt_den_namen_statt_der_kennung(ich, verwaltung, anna):
    ben = verwaltung.anlegen({"vorname": "Ben"}, WER)
    f = formular(ich.get(f"/kontakt/{anna}/bearbeiten").text)
    verwaltung.aendern(anna, {"kennengelernt_ueber": ben}, None, "Handy")
    antwort = ich.post(f"/kontakt/{anna}/bearbeiten", data=f)
    warnung = antwort.text.split('role="alert"')[1].split("</dl>")[0]
    assert antwort.status_code == 409 and "Ben" in warnung and ben not in warnung
