import io
import json
import zipfile
from datetime import date

import pytest
from helpers import BUCH, feld, vcard

from peoplebase.dav import Konflikt
from peoplebase.service import NichtGefunden, Verwaltung
from peoplebase.vcard import Ungueltig

WER = "Test"


@pytest.fixture
def anna(verwaltung):
    return verwaltung.anlegen({"vorname": "Anna", "nachname": "Muster", "geburtstag": "1990-05-06"}, WER)


@pytest.fixture
def ben(verwaltung):
    return verwaltung.anlegen({"vorname": "Ben", "nachname": "Muster"}, WER)


def beziehungen(v, uid):
    return [(b["name"], b["bezeichnung"]) for b in v.kontakt(uid)["beziehungen"]]


def test_angelegter_kontakt_kommt_auf_dem_geraet_an_und_umgekehrt(verwaltung, anna, pc):
    (text,) = pc.kontakte().values()
    assert feld(text, "UID") == anna
    pc.put("b2.vcf", vcard("b2", "Berta", "Beispiel"), neu=True)
    assert verwaltung.kontakt("b2")["name"] == "Berta Beispiel"


def test_liste_ist_nach_name_sortiert_und_durchsuchbar(verwaltung, anna, ben):
    verwaltung.anlegen({"vorname": "Änne", "nachname": "Zett", "telefone": [{"wert": "+49 (0) 241-55"}]}, WER)
    assert [k["name"] for k in verwaltung.liste()] == ["Anna Muster", "Änne Zett", "Ben Muster"]
    assert [k["name"] for k in verwaltung.liste("muster")] == ["Anna Muster", "Ben Muster"]
    assert [k["name"] for k in verwaltung.liste("muster ben")] == ["Ben Muster"]
    assert [k["name"] for k in verwaltung.liste("024155")] == ["Änne Zett"]
    assert [k["name"] for k in verwaltung.liste("anne")] == ["Änne Zett"]


def test_suche_findet_auch_woher_und_notiz(verwaltung, anna, ben):
    verwaltung.aendern(anna, {"kennengelernt": "Chor in Aachen"}, None, WER)
    assert [k["uid"] for k in verwaltung.liste("chor")] == [anna]


def test_aendern_ueber_die_anwendung(verwaltung, anna, pc):
    stand = verwaltung.kontakt(anna)["stand"]
    neu = {
        "telefone": [{"wert": "1", "label": "Mobil"}],
        "notiz": "mag Tee",
        "geschlecht": "w",
        "verstorben": True,
    }
    k = verwaltung.aendern(anna, neu, stand, WER)
    assert (k["notiz"], k["geschlecht"], k["verstorben"]) == ("mag Tee", "w", True)
    assert feld(*pc.kontakte().values(), "TEL") == "1"
    assert k["stand"] != stand


def test_aendern_mit_altem_stand_wird_abgelehnt(verwaltung, anna, pc):
    stand = verwaltung.kontakt(anna)["stand"]
    ((pfad, text),) = pc.kontakte().items()
    name = pfad.removeprefix(BUCH)
    pc.put(name, text.replace("Muster", "Meier"), etag=pc.etag(name))
    with pytest.raises(Konflikt):
        verwaltung.aendern(anna, {"notiz": "x"}, stand, WER)
    assert verwaltung.kontakt(anna)["notiz"] == ""

    stand = verwaltung.kontakt(anna)["stand"]
    verwaltung.aendern(anna, {"notiz": "erste"}, stand, WER)
    with pytest.raises(Konflikt):
        verwaltung.aendern(anna, {"notiz": "zweite"}, stand, WER)


def test_unveraendertes_speichern_hinterlaesst_keinen_verlauf(verwaltung, anna):
    k = verwaltung.kontakt(anna)
    vorher = len(verwaltung.verlauf())
    verwaltung.aendern(anna, {"vorname": "Anna", "notiz": ""}, k["stand"], WER)
    assert len(verwaltung.verlauf()) == vorher


def test_ungueltiges_geschlecht(verwaltung, anna):
    with pytest.raises(Ungueltig):
        verwaltung.aendern(anna, {"geschlecht": "x"}, None, WER)


def test_unbekannter_kontakt(verwaltung):
    with pytest.raises(NichtGefunden):
        verwaltung.kontakt("gibtsnicht")


# --- Beziehungen ---


def test_beziehung_ist_von_beiden_seiten_richtig(verwaltung, anna, ben):
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)  # Ben ist Kind von Anna
    assert beziehungen(verwaltung, anna) == [("Ben Muster", "Kind")]
    assert beziehungen(verwaltung, ben) == [("Anna Muster", "Elternteil")]


def test_bezeichnung_richtet_sich_nach_dem_geschlecht(verwaltung, anna, ben):
    verwaltung.aendern(anna, {"geschlecht": "w"}, None, WER)
    verwaltung.aendern(ben, {"geschlecht": "m"}, None, WER)
    verwaltung.beziehung_setzen(anna, "onkel_tante", ben, WER)
    assert beziehungen(verwaltung, ben) == [("Anna Muster", "Tante")]
    assert beziehungen(verwaltung, anna) == [("Ben Muster", "Neffe")]


def test_dieselbe_beziehung_gibt_es_nur_einmal(verwaltung, anna, ben):
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    verwaltung.beziehung_setzen(anna, "elternteil", ben, WER)
    verwaltung.beziehung_setzen(anna, "freund", ben, WER)
    verwaltung.beziehung_setzen(ben, "freund", anna, WER)
    assert len(beziehungen(verwaltung, anna)) == 2


def test_beziehung_mit_sich_selbst_unbekannter_art_oder_unbekannter_person(verwaltung, anna, ben):
    with pytest.raises(Ungueltig):
        verwaltung.beziehung_setzen(anna, "freund", anna, WER)
    with pytest.raises(Ungueltig):
        verwaltung.beziehung_setzen(anna, "quatsch", ben, WER)
    with pytest.raises(NichtGefunden):
        verwaltung.beziehung_setzen(anna, "freund", "gibtsnicht", WER)


def test_beziehung_entfernen(verwaltung, anna, ben):
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    verwaltung.beziehung_entfernen(verwaltung.kontakt(ben)["beziehungen"][0]["id"], WER)
    assert beziehungen(verwaltung, anna) == beziehungen(verwaltung, ben) == []


# --- Verlauf ---


def test_geloeschter_kontakt_kommt_mit_allem_zurueck(verwaltung, anna, ben, pc):
    verwaltung.aendern(anna, {"notiz": "mag Tee"}, None, WER)
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    verwaltung.loeschen(anna, WER)
    assert beziehungen(verwaltung, ben) == [] and len(pc.termine()) == 0
    verwaltung.wiederherstellen(verwaltung.verlauf(anna)[0]["id"], WER)
    assert verwaltung.kontakt(anna)["notiz"] == "mag Tee"
    assert beziehungen(verwaltung, ben) == [("Anna Muster", "Elternteil")]
    assert len(pc.termine()) == 1


def test_jede_art_von_aenderung_laesst_sich_zuruecknehmen(verwaltung, anna, ben):
    def letzte(uid):
        return verwaltung.verlauf(uid)[0]["id"]

    verwaltung.aendern(anna, {"nachname": "Neu"}, None, WER)
    verwaltung.wiederherstellen(letzte(anna), WER)
    assert verwaltung.kontakt(anna)["name"] == "Anna Muster"

    verwaltung.aendern(anna, {"notiz": "x"}, None, WER)
    verwaltung.wiederherstellen(letzte(anna), WER)
    assert verwaltung.kontakt(anna)["notiz"] == ""

    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    verwaltung.wiederherstellen(letzte(anna), WER)
    assert beziehungen(verwaltung, anna) == []
    verwaltung.wiederherstellen(letzte(ben), WER)  # auch das Zurücknehmen lässt sich zurücknehmen
    assert beziehungen(verwaltung, anna) == [("Ben Muster", "Kind")]


def test_verlauf_ist_lesbar(verwaltung, anna, ben):
    verwaltung.aendern(anna, {"nachname": "Neu", "kennengelernt": "x"}, None, WER)
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    texte = [e["text"] for e in verwaltung.verlauf(anna)]
    assert texte == [
        "Beziehung hinzugefügt: Anna Neu ist Elternteil von Ben Muster",
        "Geändert: Woher",
        "Geändert: Nachname",
        "Kontakt angelegt",
    ]


# --- Geburtstage und Export ---


def test_naechste_geburtstage(verwaltung, anna):
    verwaltung.anlegen({"vorname": "Cem", "geburtstag": "--01-02"}, WER)
    verwaltung.anlegen({"vorname": "Dora", "geburtstag": "2000-02-29"}, WER)
    v = verwaltung.geburtstage(heute=date(2026, 12, 20), tage=80)
    assert [(g["name"], g["datum"], g["wird"], g["in_tagen"]) for g in v] == [
        ("Cem", "2027-01-02", None, 13),
        ("Dora", "2027-02-28", 27, 70),
    ]


def test_verstorbene_stehen_nicht_bei_den_naechsten_geburtstagen(verwaltung, anna):
    verwaltung.aendern(anna, {"verstorben": True}, None, WER)
    assert verwaltung.geburtstage(heute=date(2026, 5, 1), tage=30) == []


def test_export_enthaelt_alles(verwaltung, anna, ben):
    verwaltung.aendern(anna, {"kennengelernt": "Chor", "geschlecht": "w"}, None, WER)
    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    with zipfile.ZipFile(io.BytesIO(verwaltung.export())) as z:
        assert set(z.namelist()) == {"kontakte.vcf", "kontakte.json"}
        assert z.read("kontakte.vcf").decode().count("BEGIN:VCARD") == 2
        daten = json.loads(z.read("kontakte.json"))
    assert {k["name"] for k in daten["kontakte"]} == {"Anna Muster", "Ben Muster"}
    assert next(k for k in daten["kontakte"] if k["uid"] == anna)["kennengelernt"] == "Chor"
    assert daten["beziehungen"] == [{"person": anna, "ist": "elternteil", "von": ben}]


def test_neustart_behaelt_beziehungen(tmp_path, verwaltung, anna, ben):
    from peoplebase.dav import Dav
    from peoplebase.store import Store

    verwaltung.beziehung_setzen(ben, "kind", anna, WER)
    store = Store(tmp_path)
    assert beziehungen(Verwaltung(Dav(tmp_path, store), store), anna) == [("Ben Muster", "Kind")]


def test_besondere_buchstaben_stehen_bei_ihrem_grundbuchstaben(verwaltung):
    for name in ("Zoe", "Łukasz", "Lea", "Ørjan", "Max"):
        verwaltung.anlegen({"vorname": name}, WER)
    assert [k["name"] for k in verwaltung.liste()] == ["Lea", "Łukasz", "Max", "Ørjan", "Zoe"]
    assert [k["name"] for k in verwaltung.liste("lukasz")] == ["Łukasz"]


def test_gegenseitige_beziehung_liest_sich_im_verlauf_richtig(verwaltung, anna, ben):
    verwaltung.beziehung_setzen(anna, "freund", ben, WER)
    text = verwaltung.verlauf(anna)[0]["text"]
    assert text.startswith("Beziehung hinzugefügt: ") and text.endswith(" (befreundet)") and " und " in text
