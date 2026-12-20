"""Abnahmetests des Abgleichs, aus Sicht der Geräte."""

import pytest
from helpers import BUCH, KALENDER, Geraet, feld, vcard

from peoplebase.dav import Dav
from peoplebase.store import Store

GEB = "BDAY:1990-05-06"


# --- Zugang ---------------------------------------------------------------


def test_falsches_passwort_wird_abgelehnt(dav):
    antwort = Geraet(dav, "falsch").propfind("/ich/")
    assert antwort.status_code == 401
    assert "Basic" in antwort.headers["WWW-Authenticate"]


def test_widerrufenes_geraet_kommt_nicht_mehr_hinein_das_andere_schon(dav, store, pc, handy):
    nummer = next(k["id"] for k in store.schluessel() if k["name"] == "Handy")
    store.schluessel_widerrufen(nummer)
    assert handy.propfind("/ich/").status_code == 401
    assert pc.propfind("/ich/").status_code == 207


def test_api_schluessel_gilt_nicht_fuer_den_abgleich(dav, store):
    assert Geraet(dav, store.schluessel_anlegen("Skript", "api")).propfind("/ich/").status_code == 401


def test_anmeldung_laesst_sich_nicht_ueber_kopfzeilen_vortaeuschen(dav):
    g = Geraet(dav, "falsch")
    for kopf in ("X-Remote-User", "Remote-User"):
        assert g.http.get(BUCH, headers={kopf: "system"}).status_code == 401


def test_apps_finden_adressbuch_und_kalender(pc):
    start = pc.propfind("/ich/", felder="<CR:addressbook-home-set/><C:calendar-home-set/>").text
    assert start.count("/ich/") >= 2
    liste = pc.propfind("/ich/", depth="1", felder="<D:resourcetype/><D:displayname/>").text
    assert BUCH in liste and KALENDER in liste
    assert "Kontakte" in liste and "Geburtstage" in liste


# --- Geburtstage ----------------------------------------------------------


def test_zehnmal_speichern_ergibt_genau_einen_geburtstag(pc, handy):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB), neu=True)
    for i in range(10):
        r = pc.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB, f"TEL:{i}"), etag=pc.etag("a1.vcf"))
        assert r.status_code == 204
    (termin,) = handy.termine().values()
    assert feld(termin, "DTSTART") == "19900506"
    assert "Anna Muster" in feld(termin, "SUMMARY")


def test_speichern_ohne_neuen_geburtstag_laesst_den_kalender_unberuehrt(pc, handy):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB), neu=True)
    marke, _, _ = handy.abgleich(KALENDER)
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB, "TEL:1"), etag=pc.etag("a1.vcf"))
    assert handy.abgleich(KALENDER, marke) == (marke, set(), set())


def test_geaenderter_geburtstag_wird_als_aenderung_desselben_termins_gemeldet(pc, handy):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB), neu=True)
    marke, (termin,), _ = handy.abgleich(KALENDER)
    uid = feld(handy.get(termin).text, "UID")
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1991-07-08"), etag=pc.etag("a1.vcf"))
    _, geaendert, weg = handy.abgleich(KALENDER, marke)
    assert (geaendert, weg) == ({termin}, set())
    text = handy.get(termin).text
    assert feld(text, "DTSTART") == "19910708" and feld(text, "UID") == uid


@pytest.mark.parametrize("wie", ["geburtstag entfernt", "kontakt geloescht"])
def test_entfernter_geburtstag_wird_als_geloescht_gemeldet(pc, handy, wie):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB), neu=True)
    marke, (termin,), _ = handy.abgleich(KALENDER)
    if wie == "geburtstag entfernt":
        pc.put("a1.vcf", vcard("a1"), etag=pc.etag("a1.vcf"))
    else:
        pc.delete(BUCH + "a1.vcf", pc.etag("a1.vcf"))
    _, geaendert, weg = handy.abgleich(KALENDER, marke)
    assert (geaendert, weg) == (set(), {termin})
    assert handy.termine() == {}


@pytest.mark.parametrize(
    "zeile",
    ["BDAY:--0506", "BDAY:--05-06", "BDAY;X-APPLE-OMIT-YEAR=1604:1604-05-06", "BDAY;VALUE=date:1604-05-06"],
)
def test_geburtstag_ohne_jahr_erscheint_ohne_jahreszahl(pc, zeile):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", zeile), neu=True)
    (termin,) = pc.termine().values()
    assert feld(termin, "DTSTART").endswith("0506")
    assert feld(termin, "SUMMARY") == "Geburtstag: Anna Muster"


@pytest.mark.parametrize(
    "zeile", ["BDAY:19900506", "BDAY:1990-05-06T00:00:00Z", "BDAY;VALUE=date:1990-05-06"]
)
def test_andere_schreibweisen_des_datums(pc, zeile):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", zeile), neu=True)
    (termin,) = pc.termine().values()
    assert feld(termin, "DTSTART") == "19900506"
    assert feld(termin, "SUMMARY") == "Geburtstag: Anna Muster (1990)"


def test_29_februar_erscheint_jedes_jahr(pc):
    from datetime import datetime

    from dateutil.rrule import rrulestr

    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:2000-02-29"), neu=True)
    (termin,) = pc.termine().values()
    regel = rrulestr(feld(termin, "RRULE"), dtstart=datetime(2000, 2, 29))
    tage = [d.strftime("%m-%d") for d in regel.between(datetime(2026, 1, 1), datetime(2029, 1, 1))]
    assert tage == ["02-28", "02-28", "02-29"]


def test_unlesbarer_geburtstag_verhindert_das_speichern_nicht(pc):
    assert pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:irgendwann"), neu=True).status_code == 201
    assert pc.termine() == {}


def test_kalender_ist_nur_lesbar(pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB), neu=True)
    ((name, text),) = pc.termine().items()
    neu = pc.http.put(name, content=text.replace("Anna", "Otto"), headers={"Content-Type": "text/calendar"})
    assert neu.status_code == 403
    assert pc.delete(name).status_code == 403
    assert pc.delete(KALENDER).status_code == 403
    assert pc.termine() == {name: text}


# --- Kontakte -------------------------------------------------------------


def test_neue_telefonnummer_erzeugt_keinen_zweiten_kontakt(pc, handy):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), neu=True)
    handy.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1", "TEL:2"), etag=handy.etag("a1.vcf"))
    (text,) = pc.kontakte().values()
    assert "TEL:1" in text and "TEL:2" in text


def test_gleiche_kennung_unter_anderem_namen_wird_abgelehnt(pc):
    pc.put("a1.vcf", vcard("a1"), neu=True)
    assert pc.put("anders.vcf", vcard("a1"), neu=True).status_code == 409
    assert len(pc.kontakte()) == 1


def test_unveraendert_zurueckschicken_aendert_nichts(pc, handy, store):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), neu=True)
    marke, _, _ = handy.abgleich(BUCH)
    etag, eintraege = handy.etag("a1.vcf"), len(store.verlauf())
    handy.put("a1.vcf", handy.get(BUCH + "a1.vcf").text, etag=etag)
    assert handy.etag("a1.vcf") == etag
    assert len(store.verlauf()) == eintraege
    assert handy.abgleich(BUCH, marke)[1:] == (set(), set())


def test_letzte_telefonnummer_loeschen_kommt_an(pc, handy):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), neu=True)
    handy.put("a1.vcf", vcard("a1"), etag=handy.etag("a1.vcf"))
    assert feld(pc.get(BUCH + "a1.vcf").text, "TEL") is None


def test_umsortieren_laesst_labels_bei_ihrer_nummer(pc, handy):
    a = ("item1.TEL:111", "item1.X-ABLabel:Garten")
    b = ("item2.TEL:222", "item2.X-ABLabel:Werkstatt")
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", *a, *b), neu=True)
    handy.put("a1.vcf", vcard("a1", "Anna", "Muster", *b, *a), etag=handy.etag("a1.vcf"))
    zeilen = pc.get(BUCH + "a1.vcf").text.lower().splitlines()
    for nummer, label in (("111", "garten"), ("222", "werkstatt")):
        gruppe = next(z for z in zeilen if z.endswith(nummer)).split(".")[0]
        assert f"{gruppe}.x-ablabel:{label}" in zeilen


def test_unbekannte_felder_bleiben_erhalten(pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "X-SONDERFELD;X-ART=b:Wert\\, mit Komma"), neu=True)
    assert "X-SONDERFELD;X-ART=b:Wert\\, mit Komma" in pc.get(BUCH + "a1.vcf").text


def test_loeschen_entfernt_genau_diesen_kontakt(pc, handy):
    for uid in ("a1", "b2", "c3"):
        pc.put(uid + ".vcf", vcard(uid, uid, "Muster", GEB), neu=True)
    marke, _, _ = pc.abgleich(BUCH)
    handy.delete(BUCH + "b2.vcf", handy.etag("b2.vcf"))
    assert pc.abgleich(BUCH, marke)[1:] == (set(), {BUCH + "b2.vcf"})
    assert set(pc.kontakte()) == {BUCH + "a1.vcf", BUCH + "c3.vcf"}
    assert len(pc.termine()) == 2


def test_gleichzeitige_aenderung_wird_abgelehnt_statt_ueberschrieben(pc, handy):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), neu=True)
    alt = handy.etag("a1.vcf")
    assert pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:2"), etag=alt).status_code == 204
    assert handy.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:3"), etag=alt).status_code == 412
    assert handy.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:3")).status_code == 412
    assert handy.delete(BUCH + "a1.vcf", alt).status_code == 412
    assert feld(pc.get(BUCH + "a1.vcf").text, "TEL") == "2"


def test_ganzes_adressbuch_laesst_sich_nicht_loeschen_ersetzen_oder_verschieben(pc):
    pc.put("a1.vcf", vcard("a1"), neu=True)
    assert pc.delete(BUCH).status_code == 403
    assert pc.http.put(BUCH, content=vcard("b2"), headers={"Content-Type": "text/vcard"}).status_code >= 400
    ziel = {"Destination": "http://test/ich/kontakte/b2.vcf"}
    assert pc.http.request("MOVE", BUCH + "a1.vcf", headers=ziel).status_code == 403
    assert set(pc.kontakte()) == {BUCH + "a1.vcf"}


def test_unbekannte_marke_wird_abgelehnt_damit_die_app_neu_laedt(pc):
    antwort = pc.http.request(
        "REPORT",
        BUCH,
        content='<D:sync-collection xmlns:D="DAV:"><D:sync-token>http://radicale.org/ns/sync/'
        + "0" * 64
        + "</D:sync-token><D:prop><D:getetag/></D:prop></D:sync-collection>",
    )
    assert antwort.status_code in (403, 409)
    assert "valid-sync-token" in antwort.text


# --- Verlauf und Neustart -------------------------------------------------


def test_verlauf_haelt_fest_wer_was_geaendert_hat(pc, handy, store):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:1"), neu=True)
    handy.put("a1.vcf", vcard("a1", "Anna", "Muster", "TEL:2"), etag=handy.etag("a1.vcf"))
    handy.delete(BUCH + "a1.vcf", handy.etag("a1.vcf"))
    weg, geaendert, neu = store.verlauf("a1")
    assert [e["wer"] for e in (neu, geaendert, weg)] == ["eM Client", "Handy", "Handy"]
    assert neu["vorher"] is None and "TEL:1" in neu["nachher"]
    assert "TEL:1" in geaendert["vorher"] and "TEL:2" in geaendert["nachher"]
    assert "TEL:2" in weg["vorher"] and weg["nachher"] is None


def test_abgelehnte_aenderung_steht_nicht_im_verlauf(pc, store):
    pc.put("a1.vcf", vcard("a1"), neu=True)
    pc.put("a1.vcf", vcard("a1", "Otto"), etag='"falsch"')
    assert len(store.verlauf()) == 1


def test_neustart_behaelt_daten_zugang_und_marke(tmp_path, store):
    passwort = store.schluessel_anlegen("Handy", "dav")
    g = Geraet(Dav(tmp_path, store), passwort)
    g.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB), neu=True)
    marken = g.abgleich(BUCH)[0], g.abgleich(KALENDER)[0]
    g = Geraet(Dav(tmp_path, Store(tmp_path)), passwort)
    assert g.abgleich(BUCH, marken[0]) == (marken[0], set(), set())
    assert g.abgleich(KALENDER, marken[1]) == (marken[1], set(), set())


def test_kalender_heilt_sich_beim_start(tmp_path, store):
    passwort = store.schluessel_anlegen("Handy", "dav")
    g = Geraet(Dav(tmp_path, store), passwort)
    g.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB), neu=True)
    (datei,) = tmp_path.rglob("geburtstage/*.ics")
    datei.unlink()
    assert g.termine() == {}
    assert len(Geraet(Dav(tmp_path, store), passwort).termine()) == 1


@pytest.mark.parametrize(
    "pfad", ["/ich//kontakte/a1.vcf", "/ich/./kontakte/a1.vcf", "/x/../ich/kontakte/a1.vcf"]
)
def test_andere_schreibweise_der_adresse_umgeht_verlauf_und_kalender_nicht(dav, store, pfad):
    import base64
    import io
    from wsgiref.util import setup_testing_defaults

    passwort = store.schluessel_anlegen("Handy", "dav")
    text = vcard("a1", "Anna", "Muster", GEB).encode()
    umgebung = {
        "REQUEST_METHOD": "PUT",
        "PATH_INFO": pfad,
        "SCRIPT_NAME": "",
        "CONTENT_TYPE": "text/vcard",
        "CONTENT_LENGTH": str(len(text)),
        "wsgi.input": io.BytesIO(text),
        "HTTP_AUTHORIZATION": "Basic " + base64.b64encode(f"ich:{passwort}".encode()).decode(),
    }
    setup_testing_defaults(umgebung)
    status = []
    dav(umgebung, lambda s, k: status.append(s))
    assert status[0].startswith("201")
    assert len(store.verlauf("a1")) == 1
    assert len(Geraet(dav, passwort).termine()) == 1


def test_umlaute_im_dateinamen(server, store, verwaltung):
    import httpx

    passwort = store.schluessel_anlegen("Handy", "dav")
    kopf = {"Content-Type": "text/vcard", "If-None-Match": "*"}
    with httpx.Client(base_url=server + "/dav", auth=("ich", passwort)) as g:
        adresse = "/ich/kontakte/%C3%84nne%20M.vcf"
        assert g.put(adresse, content=vcard("a1", "Änne", "Muster", GEB), headers=kopf).status_code == 201
        assert [e["text"] for e in verwaltung.verlauf("a1")] == ["Kontakt angelegt"]
        verwaltung.aendern("a1", {"beruf": "Müllerin"}, None, "Test")
        assert "Müllerin" in g.get(adresse).text
        assert len(verwaltung.liste()) == 1
        verwaltung.loeschen("a1", "Test")
        assert g.get(adresse).status_code == 404


def test_geraete_koennen_keine_weiteren_sammlungen_anlegen(pc):
    for methode in ("MKCOL", "MKCALENDAR"):
        assert pc.http.request(methode, "/ich/neu/").status_code == 403
