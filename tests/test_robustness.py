"""Seltsame, kaputte oder böswillige Eingaben dürfen nur sich selbst schaden."""

import base64

import httpx
import pytest
from helpers import BUCH, Geraet, feld, formular, vcard

from peoplebase.dav import Dav
from peoplebase.vcard import Ungueltig, als_dict, anwenden, lesen

GEB = "BDAY:1990-05-06"
B64 = base64.b64encode

SELTSAM = {
    "steuerzeichen": ["NOTE;ENCODING=QUOTED-PRINTABLE:Hallo=0CWelt"],
    "ungueltiges unicode": ["NOTE:a\ufffeb"],
    "jahr 1": ["BDAY:0001-05-06"],
    "jahr 190": ["BDAY:0190-05-06"],
    "jahr 9999": ["BDAY:9999-12-31"],
    "30. februar": ["BDAY:1990-02-30"],
    "label als bytes": ["item1.TEL:1", "item1.X-ABLabel;ENCODING=B:aGk="],
    "titel als bytes": ["TITLE;ENCODING=b:" + B64(b"Chef").decode()],
    "spitzname als bytes": ["NICKNAME;ENCODING=b:/w=="],
}


@pytest.mark.parametrize("zeilen", SELTSAM.values(), ids=SELTSAM)
def test_seltsame_karte_legt_nichts_lahm(dav, store, verwaltung, tmp_path, pc, zeilen):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB), neu=True)
    pc.put("b2.vcf", vcard("b2", "Ben", "Seltsam", *zeilen), neu=True)
    assert "Anna Muster" in [k["name"] for k in verwaltung.liste()]
    assert "Ben Seltsam" in [k["name"] for k in verwaltung.liste()]
    verwaltung.geburtstage(366)
    verwaltung.verlauf()
    verwaltung.export()
    pc.put("a1.vcf", vcard("a1"), etag=pc.etag("a1.vcf"))
    assert not any("Anna" in t for t in pc.termine().values())
    Dav(tmp_path, store)  # auch der Neustart klappt


def test_anzeigename_als_bytes(verwaltung, pc):
    karte = vcard("a1").replace("FN:Anna Muster", "FN;ENCODING=b:" + B64(b"Anna").decode())
    pc.put("a1.vcf", karte, neu=True)
    assert [k["name"] for k in verwaltung.liste()] == ["Anna"]
    verwaltung.export()


def test_schon_gespeicherte_kaputte_karte_legt_den_start_nicht_lahm(tmp_path, store, dav, pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "NOTE:hier"), neu=True)
    pc.put("b2.vcf", vcard("b2", "Ben", "Muster", GEB), neu=True)
    (datei,) = tmp_path.rglob("kontakte/a1.vcf")
    datei.write_text(datei.read_text().replace("hier", "hi\ufffeer"))
    assert len(Dav(tmp_path, store).karten()) == 2


def test_eigene_eingaben_mit_unzulaessigen_zeichen_werden_abgelehnt(verwaltung):
    for felder in ({"vorname": "x\ufffe"}, {"vorname": "A", "notiz": "x\x0cy"}, {"vorname": "\ud800"}):
        with pytest.raises(Ungueltig):
            verwaltung.anlegen(felder, "Test")


@pytest.mark.parametrize("jahr", ["0001", "1604", "1799", "2201"])
def test_unsinnige_jahre_werden_abgelehnt(jahr):
    with pytest.raises(Ungueltig):
        anwenden(None, {"uid": "a", "vorname": "A", "geburtstag": f"{jahr}-05-06"})


def test_karte_ohne_anzeigename_oder_kennung_wird_ergaenzt(pc, verwaltung):
    ohne_fn = vcard("a1").replace("FN:Anna Muster\r\n", "")
    assert pc.put("a1.vcf", ohne_fn, neu=True).status_code == 201
    ohne_uid = vcard("b2", "Ben").replace("UID:b2\r\n", "")
    assert pc.put("b2.vcf", ohne_uid, neu=True).status_code == 201
    assert pc.put("b2.vcf", ohne_uid, etag=pc.etag("b2.vcf")).status_code == 204
    assert [k["name"] for k in verwaltung.liste()] == ["Anna Muster", "Ben Muster"]


# --- Schutz des Adressbuchs ---


def test_adressbuch_laesst_sich_nicht_umwidmen(pc, verwaltung):
    pc.put("a1.vcf", vcard("a1"), neu=True)
    weg = (
        '<D:propertyupdate xmlns:D="DAV:"><D:remove><D:prop><D:resourcetype/></D:prop></D:remove>'
        "</D:propertyupdate>"
    )
    assert pc.http.request("PROPPATCH", BUCH, content=weg).status_code == 403
    assert len(verwaltung.liste()) == 1


def test_doppelter_vorsatz_hinter_dem_proxy_umgeht_nichts(server, store, verwaltung):
    passwort = store.schluessel_anlegen("Handy", "dav")
    kopf = {"X-Forwarded-For": "1.2.3.4", "X-Forwarded-Prefix": "/dav", "Content-Type": "text/vcard"}
    with httpx.Client(base_url=server, auth=("ich", passwort), headers=kopf) as g:
        assert g.put("/dav/dav/ich/kontakte/a1.vcf", content=vcard("a1")).status_code in (403, 404)
        assert verwaltung.liste() == []
        assert g.put("/dav/ich/kontakte/a1.vcf", content=vcard("a1")).status_code == 201
        assert len(verwaltung.verlauf()) == 1


def test_hochladen_ohne_laengenangabe(server, store, verwaltung):
    def stueckweise():
        yield vcard("a1").encode()[:30]
        yield vcard("a1").encode()[30:]

    passwort = store.schluessel_anlegen("Handy", "dav")
    antwort = httpx.put(
        server + "/dav/ich/kontakte/a1.vcf",
        content=stueckweise(),
        auth=("ich", passwort),
        headers={"Content-Type": "text/vcard"},
    )
    assert antwort.status_code == 201 and len(verwaltung.liste()) == 1


def test_zu_grosse_karte_wird_abgelehnt(pc):
    riesig = vcard("a1", "Anna", "Muster", "NOTE:" + "x" * 21_000_000)
    assert pc.put("a1.vcf", riesig, neu=True).status_code == 413


# --- Treue zu fremden Angaben ---


@pytest.mark.parametrize(
    "zeile",
    [
        "X-ANDROID-CUSTOM:vnd.android.cursor.item/relation;Otto;14;;;",
        "X-FREMD:a\\;b,c;d\\\\e\\nf",
        "URL:https://example.org/a;b,c",
        "CATEGORIES:Chor,Familie",
    ],
)
def test_unbekannte_felder_behalten_ihre_trennzeichen(pc, verwaltung, zeile):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", zeile), neu=True)
    assert zeile in pc.get(BUCH + "a1.vcf").text.replace("\r\n ", "").splitlines()
    verwaltung.aendern("a1", {"beruf": "Chefin"}, None, "Test")
    assert zeile in pc.get(BUCH + "a1.vcf").text.replace("\r\n ", "").splitlines()


def test_eigene_labels_mit_komma_bleiben_lesbar(pc, verwaltung):
    pc.put("a1.vcf", vcard("a1", "A", "B", "item1.TEL:1", "item1.X-ABLabel:Oma\\, Opa"), neu=True)
    assert verwaltung.kontakt("a1")["telefone"][0]["label"] == "Oma, Opa"


def test_adresse_mit_postfach_zusatz_und_zeilenumbruch_bleibt_vollstaendig():
    karte = vcard("a1", "A", "B", "ADR;TYPE=HOME:Postfach 9;c/o Otto;Weg 1\\nHinterhaus;Ort;;12345;D")
    (alt,) = als_dict(lesen(karte))["adressen"]
    assert (alt["postfach"], alt["zusatz"], alt["strasse"]) == ("Postfach 9", "c/o Otto", "Weg 1\nHinterhaus")
    neu = anwenden(karte, {"adressen": [alt, {"strasse": "Weg 2", "ort": "X"}]})
    assert als_dict(lesen(neu))["adressen"][0] == alt
    neu = anwenden(karte, {"adressen": [{**alt, "plz": "54321"}]})
    assert feld(neu, "ADR") == "Postfach 9;c/o Otto;Weg 1\\nHinterhaus;Ort;;54321;D"


def test_umbenannte_firma_heisst_ueberall_neu():
    karte = anwenden(None, {"uid": "a", "firma": "Alt GmbH"})
    assert als_dict(lesen(anwenden(karte, {"firma": "Neu GmbH"})))["name"] == "Neu GmbH"


def test_titel_bleibt_im_anzeigenamen():
    karte = (
        vcard("a1")
        .replace("FN:Anna Muster", "FN:Dr. Anna Muster")
        .replace("N:Muster;Anna;;;", "N:Muster;Anna;;Dr.;")
    )
    assert als_dict(lesen(anwenden(karte, {"nachname": "Neu"})))["name"] == "Dr. Anna Neu"


# --- Sonstiges ---


@pytest.mark.parametrize("uid", ["AB/cd+1=", "x?y#z%41", "..", "a b", "~YWJj", "ü"])
def test_kontakte_mit_ungewoehnlicher_kennung_lassen_sich_im_browser_pflegen(server, pc, verwaltung, uid):
    import re

    pc.put("a1.vcf", vcard(uid), neu=True)
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as ich:
        ich.get("/anmelden")
        (adresse,) = re.findall(r'href="(/kontakt/[^"]+)"', ich.get("/menschen").text)
        assert "Anna Muster" in ich.get(adresse).text
        angaben = formular(ich.get(adresse + "/bearbeiten").text) | {"notiz": "x"}
        assert ich.post(adresse + "/bearbeiten", data=angaben).status_code == 200
    assert verwaltung.kontakt(uid)["notiz"] == "x"


def test_token_mit_unpassendem_verfahren_wird_abgelehnt(server, anmeldedienst):
    teile = anmeldedienst.unterschreiben().split(".")
    teile[0] = base64.urlsafe_b64encode(b'{"alg":"ES256","kid":"k1","typ":"JWT"}').decode().rstrip("=")
    kopf = {"Authorization": "Bearer " + ".".join(teile)}
    assert httpx.post(server + "/mcp", json={}, headers=kopf).status_code == 401


def test_abmelden_entwertet_auch_kopierte_cookies(server):
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as ich:
        ich.get("/anmelden")
        kopie = dict(ich.cookies)
        ich.post("/abmelden")
    assert httpx.get(server + "/", cookies=kopie).status_code == 303


def test_misslungenes_anlegen_hinterlaesst_keinen_halben_kontakt(verwaltung, store, monkeypatch):
    def kaputt(*_):
        raise OSError("Platte voll")

    monkeypatch.setattr(store, "zusatz_setzen", kaputt)
    with pytest.raises(OSError):
        verwaltung.anlegen({"vorname": "Anna", "notiz": "x"}, "Test")
    assert verwaltung.liste() == []


def test_geraet_bekommt_erfolg_gemeldet_wenn_nur_der_verlauf_scheitert(pc, store, monkeypatch):
    def kaputt(*_):
        raise OSError("Platte voll")

    monkeypatch.setattr(store, "merken", kaputt)
    assert pc.put("a1.vcf", vcard("a1", "Anna", "Muster", GEB), neu=True).status_code == 201
    assert len(pc.termine()) == 1


def test_passwort_gilt_nur_fuer_den_benutzer_ich(dav, store):
    assert Geraet(dav, store.schluessel_anlegen("Handy", "dav"), "system").propfind("/").status_code == 401
