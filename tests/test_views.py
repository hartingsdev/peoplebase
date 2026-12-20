"""Was die Ansichten Heute, Menschen und Netz an Daten brauchen."""

import sqlite3

import pytest
from helpers import BUCH, feld, formular, vcard

from peoplebase.store import Store
from peoplebase.vcard import als_dict, anwenden, lesen

WER = "Test"


def person(v, vorname, **mehr):
    return v.anlegen({"vorname": vorname, **mehr}, WER)


# --- Kreise ---


def test_kreise_stehen_als_kategorien_in_der_vcard(pc, verwaltung):
    pc.put(
        "a1.vcf",
        vcard("a1", "Anna", "Muster", "CATEGORIES:Familie,Chor\\, Aachen", "CATEGORIES:Nachbarn"),
        neu=True,
    )
    assert verwaltung.kontakt("a1")["kreise"] == ["Familie", "Chor, Aachen", "Nachbarn"]
    verwaltung.aendern("a1", {"kreise": ["Chor, Aachen", "Freunde"]}, None, WER)
    assert feld(pc.get(BUCH + "a1.vcf").text, "CATEGORIES") == "Chor\\, Aachen,Freunde"
    verwaltung.aendern("a1", {"kreise": []}, None, WER)
    assert feld(pc.get(BUCH + "a1.vcf").text, "CATEGORIES") is None


def test_kreise_ohne_doppelte_und_leere():
    karte = anwenden(None, {"uid": "a", "vorname": "A", "kreise": ["Chor", " Chor ", "", "Arbeit"]})
    assert als_dict(lesen(karte))["kreise"] == ["Chor", "Arbeit"]


def test_uebersicht_der_kreise_zaehlt_und_beginnt_mit_den_ueblichen(verwaltung):
    person(verwaltung, "A", kreise=["Chor", "Freunde"])
    person(verwaltung, "B", kreise=["Chor"])
    assert verwaltung.kreise() == [("Familie", 0), ("Freunde", 1), ("Arbeit", 0), ("Chor", 2)]


def test_kreise_im_formular(ich, verwaltung):
    uid = person(verwaltung, "Anna", kreise=["Chor"])
    f = formular(ich.get(f"/kontakt/{uid}/bearbeiten").text)
    assert f["kreise"] == ["Chor"]
    ich.post(f"/kontakt/{uid}/bearbeiten", data=f | {"kreise": ["Chor", "Familie"], "kreis_neu": "Nachbarn"})
    assert verwaltung.kontakt(uid)["kreise"] == ["Chor", "Familie", "Nachbarn"]


# --- Zu ergänzen ---


def namen(v):
    return [k["name"] for k in v.zu_ergaenzen()]


def test_zu_ergaenzen_ist_wer_ohne_woher_und_beziehung_dasteht(verwaltung, pc):
    anna = person(verwaltung, "Anna", kennengelernt="Chor")
    person(verwaltung, "Alt", verstorben=True)
    ben = person(verwaltung, "Ben")
    pc.put("l1.vcf", vcard("l1", "Lena", "Neu"), neu=True)
    assert namen(verwaltung) == ["Lena Neu", "Ben"]  # die neuesten zuerst
    assert verwaltung.zu_ergaenzen()[0]["von"] == "eM Client"
    assert verwaltung.zu_ergaenzen()[0]["seit"]
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    assert namen(verwaltung) == ["Lena Neu"]
    verwaltung.aendern("l1", {"uebersprungen": True}, None, WER)
    assert namen(verwaltung) == []


def test_vorschlaege_sind_die_haeufigsten_bisherigen_orte(verwaltung):
    for woher in ("Chor", "Chor", "Arbeit\nseit 2020", "", "Chor", "Arbeit"):
        person(verwaltung, "X", kennengelernt=woher)
    assert verwaltung.herkunft(4) == ["Chor", "Arbeit"]


def test_ergaenzen_auf_der_startseite(ich, verwaltung):
    lena, tom = person(verwaltung, "Lena"), person(verwaltung, "Tom")
    stand = verwaltung.kontakt(lena)["stand"]
    seite = ich.post(f"/kontakt/{lena}/ergaenzen", data={"stand": stand, "kennengelernt": "Yoga"})
    assert seite.url.path == "/" and verwaltung.kontakt(lena)["kennengelernt"] == "Yoga"
    stand = verwaltung.kontakt(tom)["stand"]
    ich.post(f"/kontakt/{tom}/ergaenzen", data={"stand": stand, "ueberspringen": "ja"})
    assert namen(verwaltung) == []


def test_leere_antwort_auf_woher_aendert_nichts(ich, verwaltung):
    lena = person(verwaltung, "Lena")
    stand = verwaltung.kontakt(lena)["stand"]
    ich.post(f"/kontakt/{lena}/ergaenzen", data={"stand": stand, "kennengelernt": " "})
    assert namen(verwaltung) == ["Lena"]


def test_aelterer_datenbestand_bekommt_die_neue_spalte(tmp_path):
    db = sqlite3.connect(tmp_path / "peoplebase.sqlite")
    db.execute(
        "CREATE TABLE zusatz (uid TEXT PRIMARY KEY, kennengelernt TEXT NOT NULL DEFAULT '',"
        " notiz TEXT NOT NULL DEFAULT '', geschlecht TEXT NOT NULL DEFAULT '', verstorben INTEGER NOT NULL DEFAULT 0)"
    )
    db.execute("INSERT INTO zusatz (uid, kennengelernt) VALUES ('a', 'Chor')")
    db.commit()
    db.close()
    store = Store(tmp_path)
    Store(tmp_path)
    assert store.zusatz()["a"]["kennengelernt"] == "Chor" and store.zusatz()["a"]["uebersprungen"] is False
    store.zusatz_setzen("a", store.zusatz()["a"] | {"uebersprungen": True}, WER)
    assert store.zusatz()["a"]["uebersprungen"] is True


def test_alter_verlaufseintrag_ohne_neue_angabe_laesst_sich_zuruecknehmen(verwaltung, store):
    uid = person(verwaltung, "Anna", kennengelernt="neu")
    store.merken(WER, "zusatz", uid, '{"geschlecht": "w", "kennengelernt": "alt", "verstorben": false}', "{}")
    verwaltung.wiederherstellen(store.verlauf(uid)[0]["id"], WER)
    assert verwaltung.kontakt(uid)["kennengelernt"] == "alt"


# --- Netz ---


def test_netz_enthaelt_verbundene_personen_und_beide_bezeichnungen(verwaltung):
    anna = person(verwaltung, "Anna", geschlecht="w")
    ben = person(verwaltung, "Ben", geschlecht="m")
    allein = person(verwaltung, "Allein")
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    netz = verwaltung.netz()
    assert {p["uid"] for p in netz["personen"]} == {anna, ben}
    assert netz["kanten"] == [{"a": anna, "b": ben, "art": "elternteil", "a_ist": "Mutter", "b_ist": "Sohn"}]
    assert [p["uid"] for p in netz["allein"]] == [allein]


def test_netz_ohne_geloeschte(verwaltung):
    anna, ben = person(verwaltung, "Anna"), person(verwaltung, "Ben")
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    verwaltung.loeschen(ben, WER)
    assert verwaltung.netz()["kanten"] == [] and verwaltung.netz()["personen"] == []


def test_netzseite_maskiert_namen(ich, verwaltung):
    anna, ben = person(verwaltung, "</script><script>alert(1)"), person(verwaltung, "Ben")
    verwaltung.beziehung_setzen(ben, "freund", anna, WER)
    assert "<script>alert(1)" not in ich.get("/netz").text


# --- Einzelne Werte direkt ändern ---


@pytest.fixture
def anna(verwaltung):
    telefone = [{"wert": "1", "label": "Mobil"}, {"wert": "2", "label": "Boot"}]
    return person(verwaltung, "Anna", telefone=telefone, emails=[{"wert": "a@example.org"}])


def setzen(ich, verwaltung, uid, **angaben):
    return ich.post(f"/kontakt/{uid}/feld", data={"stand": verwaltung.kontakt(uid)["stand"], **angaben})


def test_einzelnen_wert_aendern_ergaenzen_und_entfernen(ich, verwaltung, anna):
    antwort = setzen(ich, verwaltung, anna, feld="telefone", nr="1", wert="22")
    assert antwort.status_code == 200 and "22" in antwort.text and "<html" not in antwort.text
    assert verwaltung.kontakt(anna)["telefone"][1] == {"wert": "22", "label": "Boot"}
    setzen(ich, verwaltung, anna, feld="telefone", nr="2", wert="3")
    setzen(ich, verwaltung, anna, feld="telefone", nr="0", wert="")
    assert [t["wert"] for t in verwaltung.kontakt(anna)["telefone"]] == ["22", "3"]
    setzen(ich, verwaltung, anna, feld="kennengelernt", wert="Chor")
    setzen(ich, verwaltung, anna, feld="notiz", wert="eins\r\nzwei")
    k = verwaltung.kontakt(anna)
    assert (k["kennengelernt"], k["notiz"]) == ("Chor", "eins\nzwei")


def test_einzelner_wert_mit_altem_stand_wird_abgelehnt(ich, verwaltung, anna):
    stand = verwaltung.kontakt(anna)["stand"]
    verwaltung.aendern(anna, {"telefone": [{"wert": "9"}]}, None, "Handy")
    antwort = ich.post(
        f"/kontakt/{anna}/feld", data={"stand": stand, "feld": "telefone", "nr": "1", "wert": "x"}
    )
    assert antwort.status_code == 409 and "inzwischen" in antwort.text
    assert verwaltung.kontakt(anna)["telefone"] == [{"wert": "9", "label": ""}]


@pytest.mark.parametrize(
    "angaben",
    [
        {"feld": "uid", "wert": "x"},
        {"feld": "geschlecht", "wert": "x"},
        {"feld": "telefone", "nr": "7", "wert": "x"},
        {"feld": "telefone", "nr": "-1", "wert": "x"},
        {"feld": "telefone", "nr": "a", "wert": "x"},
        {"feld": "telefone", "wert": "x"},
    ],
)
def test_unsinnige_einzelwerte(ich, verwaltung, anna, angaben):
    vorher = verwaltung.kontakt(anna)
    assert setzen(ich, verwaltung, anna, **angaben).status_code == 400
    assert verwaltung.kontakt(anna) == vorher


# --- Seiten ---


def test_ansichten_und_ausschnitte(ich, verwaltung, anna):
    verwaltung.aendern(anna, {"kreise": ["Chor"]}, None, WER)
    person(verwaltung, "Ben")
    assert ">Ben<" not in ich.get("/menschen", params={"kreis": "Chor"}).text
    assert "Anna" in ich.get("/menschen", params={"kreis": "Chor"}).text
    assert "Anna" in ich.get("/").text and "Ben" in ich.get("/menschen").text
    ganz = ich.get(f"/kontakt/{anna}").text
    teil = ich.get(f"/kontakt/{anna}", headers={"X-Teil": "person"}).text
    assert "<html" in ganz and "<html" not in teil and "Anna" in teil
