"""Weboberfläche und Anmeldung im Browser, über echtes HTTP."""

import base64
import io
import re
import zipfile

import httpx
import pytest
from hilfen import vcard

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


@pytest.fixture
def gast(server):
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as c:
        yield c


@pytest.fixture
def ich(gast):
    antwort = gast.get("/anmelden")
    assert antwort.status_code == 200 and antwort.url.path == "/"
    return gast


# --- Anmeldung ---


@pytest.mark.parametrize("pfad", ["/", "/kontakt/a1", "/kontakt/a1/foto", "/verlauf", "/zugaenge", "/export"])
def test_ohne_anmeldung_ist_nichts_zu_sehen(gast, verwaltung, pfad):
    verwaltung.anlegen({"vorname": "Geheimperson"}, "Test")
    antwort = gast.get(pfad, follow_redirects=False)
    assert antwort.status_code == 303 and antwort.headers["Location"] == "/anmelden"
    assert "Geheimperson" not in antwort.text


@pytest.mark.parametrize("pfad", ["/kontakt/a1", "/zugaenge", "/verlauf/1/wiederherstellen"])
def test_ohne_anmeldung_laesst_sich_nichts_aendern(gast, store, pfad):
    assert gast.post(pfad, data={"name": "x", "art": "api"}, follow_redirects=False).status_code == 303
    assert store.schluessel() == []


def test_fremdes_konto_wird_abgewiesen_und_erfaehrt_seine_kennung(gast, anmeldedienst):
    anmeldedienst.sub = "jemand-anderes"
    antwort = gast.get("/anmelden")
    assert antwort.status_code == 403 and "jemand-anderes" in antwort.text
    assert gast.get("/", follow_redirects=False).status_code == 303


def test_untergeschobene_rueckkehr_wird_abgelehnt(gast):
    antwort = gast.get("/anmelden/zurueck?code=x&state=y", follow_redirects=False)
    assert antwort.status_code == 400


def test_abmelden(ich):
    ich.post("/abmelden", follow_redirects=False)
    assert ich.get("/", follow_redirects=False).status_code == 303


def test_formulare_von_fremden_seiten_werden_abgelehnt(ich, store):
    for kopf in ({"Origin": "https://boese.example"}, {"Origin": "null"}):
        antwort = ich.post("/zugaenge", data={"name": "x", "art": "api"}, headers=kopf)
        assert antwort.status_code == 403
    assert store.schluessel() == []


def test_schutzkopfzeilen(ich):
    kopf = ich.get("/").headers
    assert "default-src 'self'" in kopf["Content-Security-Policy"]
    assert kopf["X-Content-Type-Options"] == "nosniff"
    assert kopf["Cache-Control"] == "no-store"


# --- Seiten ---


def test_liste_und_suche(ich, verwaltung):
    verwaltung.anlegen({"vorname": "Anna", "nachname": "Muster"}, "Test")
    verwaltung.anlegen({"vorname": "Ben"}, "Test")
    assert "Anna Muster" in ich.get("/").text and "Ben" in ich.get("/").text
    gefunden = ich.get("/", params={"suche": "muster"}).text
    assert "Anna Muster" in gefunden and ">Ben<" not in gefunden


def test_kontakt_zeigt_daten_und_maskiert_html(ich, verwaltung):
    uid = verwaltung.anlegen(
        {
            "vorname": "<script>alert(1)</script>",
            "telefone": [{"wert": "+49 1", "label": "Mobil"}],
            "geburtstag": "--05-06",
        },
        "Test",
    )
    seite = ich.get(f"/kontakt/{uid}").text
    assert "<script>alert" not in seite and "&lt;script&gt;" in seite
    assert "+49 1" in seite and "Mobil" in seite and "6. Mai" in seite


def test_unbekannter_kontakt_ergibt_404(ich):
    assert ich.get("/kontakt/gibtsnicht").status_code == 404


def test_nachpflegen(ich, verwaltung):
    uid = verwaltung.anlegen({"vorname": "Anna"}, "Test")
    angaben = {
        "stand": verwaltung.kontakt(uid)["stand"],
        "kennengelernt": "Chor",
        "notiz": "mag Tee",
        "geschlecht": "w",
        "verstorben": "ja",
    }
    assert ich.post(f"/kontakt/{uid}", data=angaben).status_code == 200
    k = verwaltung.kontakt(uid)
    assert (k["kennengelernt"], k["notiz"], k["geschlecht"], k["verstorben"]) == (
        "Chor",
        "mag Tee",
        "w",
        True,
    )
    del angaben["verstorben"]
    ich.post(f"/kontakt/{uid}", data={**angaben, "stand": k["stand"]})
    assert verwaltung.kontakt(uid)["verstorben"] is False


def test_nachpflegen_mit_altem_stand_verliert_die_eingabe_nicht(ich, verwaltung):
    uid = verwaltung.anlegen({"vorname": "Anna"}, "Test")
    alt = verwaltung.kontakt(uid)["stand"]
    verwaltung.aendern(uid, {"notiz": "vom Handy"}, None, "Test")
    antwort = ich.post(f"/kontakt/{uid}", data={"stand": alt, "kennengelernt": "", "notiz": "mein Text"})
    assert antwort.status_code == 409
    assert "mein Text" in antwort.text and "vom Handy" in antwort.text
    assert verwaltung.kontakt(uid)["notiz"] == "vom Handy"


def test_beziehung_hinzufuegen_und_entfernen(ich, verwaltung):
    anna = verwaltung.anlegen({"vorname": "Anna"}, "Test")
    ben = verwaltung.anlegen({"vorname": "Ben"}, "Test")
    ich.post(f"/kontakt/{anna}/beziehung", data={"person": ben, "art": "kind"})
    (b,) = verwaltung.kontakt(anna)["beziehungen"]
    assert (b["name"], b["bezeichnung"]) == ("Ben", "Kind")
    assert "Elternteil" in ich.get(f"/kontakt/{ben}").text
    ich.post(f"/kontakt/{anna}/beziehung/{b['id']}/entfernen")
    assert verwaltung.kontakt(anna)["beziehungen"] == []


def test_foto(ich, pc):
    bild = base64.b64encode(PNG).decode()
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", f"PHOTO;ENCODING=b;TYPE=PNG:{bild}"), neu=True)
    antwort = ich.get("/kontakt/a1/foto")
    assert antwort.content == PNG and antwort.headers["Content-Type"] == "image/png"
    assert "/kontakt/a1/foto" in ich.get("/kontakt/a1").text


def test_foto_das_keines_ist_wird_nicht_ausgeliefert(ich, pc):
    boese = base64.b64encode(b"<html><script>alert(1)</script>").decode()
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", f"PHOTO;ENCODING=b;TYPE=PNG:{boese}"), neu=True)
    assert ich.get("/kontakt/a1/foto").status_code == 404


def test_verlauf_und_wiederherstellen(ich, verwaltung):
    uid = verwaltung.anlegen({"vorname": "Anna"}, "Test")
    verwaltung.loeschen(uid, "Handy")
    seite = ich.get("/verlauf").text
    assert "Kontakt gelöscht" in seite and "Handy" in seite
    ich.post(f"/verlauf/{verwaltung.verlauf()[0]['id']}/wiederherstellen")
    assert verwaltung.kontakt(uid)["name"] == "Anna"


def test_zugang_anlegen_zeigt_das_passwort_einmal(ich, server):
    seite = ich.post("/zugaenge", data={"name": "Handy", "art": "dav"}).text
    passwort = re.search(r"<code[^>]*>([a-z2-9]{5}(?:-[a-z2-9]{5}){3})</code>", seite)[1]
    assert httpx.request("PROPFIND", server + "/dav/ich/", auth=("ich", passwort)).status_code == 207
    danach = ich.get("/zugaenge").text
    assert "Handy" in danach and passwort not in danach


def test_zugang_widerrufen(ich, store):
    store.schluessel_anlegen("Handy", "dav")
    ich.post(f"/zugaenge/{store.schluessel()[0]['id']}/widerrufen")
    assert store.schluessel() == []


def test_export_im_browser_und_mit_schluessel(ich, server, store, verwaltung):
    verwaltung.anlegen({"vorname": "Anna"}, "Test")
    leser = {"Authorization": "Bearer " + store.schluessel_anlegen("Sicherung", "api-lesen")}
    for antwort in (ich.get("/export"), httpx.get(server + "/export", headers=leser)):
        assert zipfile.ZipFile(io.BytesIO(antwort.content)).testzip() is None


# --- Abgleich über den echten Server ---


def test_geraete_finden_den_abgleich_ueber_die_startadresse(server, store):
    passwort = store.schluessel_anlegen("Handy", "dav")
    for art in ("carddav", "caldav"):
        antwort = httpx.request("PROPFIND", f"{server}/.well-known/{art}", follow_redirects=False)
        assert antwort.status_code in (301, 307, 308)
        assert antwort.headers["Location"].endswith("/dav/")
    with httpx.Client(base_url=server, auth=("ich", passwort)) as g:
        frage = '<D:propfind xmlns:D="DAV:"><D:prop><D:current-user-principal/></D:prop></D:propfind>'
        antwort = g.request("PROPFIND", "/dav/", content=frage, headers={"Depth": "0"})
        assert "/dav/ich/" in antwort.text
        adresse = "/dav/ich/kontakte/a1.vcf"
        kopf = {"Content-Type": "text/vcard", "If-None-Match": "*"}
        assert g.put(adresse, content=vcard("a1"), headers=kopf).status_code == 201
        assert "Anna Muster" in g.get(adresse).text


def test_lebenszeichen(gast):
    assert gast.get("/healthz").json() == {"ok": True}
