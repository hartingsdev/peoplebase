"""Ein Bestand, in dem alles einmal vorkommt, und ein Gang durch alle Seiten und Meldungen.

Die Werte sind erfunden und an ihren Wörtern erkennbar (EIGENE). Alles andere, was eine Seite zeigt,
muss aus den Texten der Oberfläche kommen.
"""

import io
from datetime import date, timedelta

from helpers import formular
from PIL import Image

WER = "Weboberfläche"  # so steht es in vorhandenen Datenbanken
EIGENE = (
    *("Zora", "Quill", "Yan", "Quux", "Wim", "Vex", "Plonk", "Fnord", "Blip", "Grault", "Garply"),
    *("Waldo", "Xyzzy", "Corge", "Thud", "Signal", "Phonix", "Sonde", "Krill", "Immich", "fotos", "example"),
)


def bestuecken(v, store) -> dict[str, str]:
    """Legt den Bestand an und gibt die UIDs zurück."""
    bald = date.today() + timedelta(days=1)
    vorne = f"{bald.year - 43}-{bald:%m-%d}" if (bald.month, bald.day) != (2, 29) else "1980-02-28"
    adresse = {"strasse": "Xyzzy 1", "plz": "1", "ort": "Corge", "land": "Thud"}
    uid = {
        "yan": v.anlegen({"vorname": "Yan", "geschlecht": "m", "geburtstag": "--05-06"}, WER),
        "wim": v.anlegen({"vorname": "Wim", "verstorben": True, "todestag": "2020-03"}, "Phonix"),
        "vex": v.anlegen({"vorname": "Vex"}, "KI (OAuth)"),
        "blip": v.anlegen({"vorname": "Blip"}, "Phonix"),
        "thud": v.anlegen({"vorname": "Thud", "geburtstag": f"{date.today().year - 1}-01-01"}, "Phonix"),
    }
    uid["zora"] = v.anlegen(
        {
            "vorname": "Zora",
            "nachname": "Quill",
            "spitzname": "Quux",
            "beruf": "Plonk",
            "firma": "Fnord",
            "geburtstag": vorne,
            "geschlecht": "w",
            "notiz": "Grault",
            "kennengelernt": "Garply",
            "kennengelernt_am": "1.9.2014",
            "kennengelernt_ort": "Corge",
            "kennengelernt_ueber": uid["yan"],
            "essen": "Blip",
            "kreise": ["Waldo"],
            "telefone": [{"wert": "1", "label": "Mobil"}, {"wert": "2", "label": "Arbeit"}, {"wert": "3"}],
            "emails": [{"wert": "zora@example.org", "label": "Privat"}, {"wert": "q@example.org"}],
            "adressen": [{**adresse, "label": "Privat"}, adresse],
            "kontaktwege": [
                {"wert": "https://example.org", "label": ""},
                {"wert": "@zora", "label": "Signal"},
            ],
        },
        WER,
    )
    z = uid["zora"]
    v.beziehung_setzen(uid["yan"], "kind", z, WER)
    v.beziehung_setzen(uid["wim"], "freund", z, WER)
    v.beziehung_setzen(uid["wim"], "kollege", uid["yan"], WER)
    v.beziehung_entfernen(store.beziehungen()[-1]["id"], WER)
    v.eintrag_setzen(z, "notiz", {"text": "Waldo", "datum": "2014"}, WER)
    v.eintrag_setzen(z, "ereignis", {"titel": "Xyzzy", "datum": "9.2014", "text": "Corge"}, WER)
    v.eintrag_setzen(z, "geschenk", {"titel": "Blip", "wert": "20", "erledigt": True}, WER)
    v.eintrag_setzen(z, "haustier", {"titel": "Krill", "wert": "Thud"}, WER)
    v.eintrag_setzen(z, "link", {"titel": "Immich", "wert": "https://fotos.example.org/1"}, WER)
    v.eintrag_setzen(z, "haustier", {"titel": "Grault"}, WER)
    v.eintrag_entfernen(z, v.kontakt(z)["eintraege"]["haustier"][-1]["id"], WER)
    v.aendern(z, {"beruf": "Sonde", "telefone": v.kontakt(z)["telefone"][:2]}, None, "Phonix")
    v.aendern(z, {"uebersprungen": True, "essen": "Krill"}, None, "Phonix")
    weg = v.anlegen({"vorname": "Vex", "nachname": "Krill"}, WER)
    v.loeschen(weg, WER)
    for art in ("dav", "api", "api-lesen"):
        store.schluessel_anlegen("Sonde", art)
    return uid


def ansehen(http, uid: dict[str, str]) -> dict[str, object]:
    """Alle Seiten, die sich ansehen lassen."""
    z = f"/kontakt/{uid['zora']}"
    pfade = {
        "heute": "/",
        "menschen": "/menschen",
        "person": z,
        "netz": "/netz",
        "neu": "/neu",
        "gewaehlt": f"/netz?person={uid['zora']}",
        "bearbeiten": z + "/bearbeiten",
        "verlauf": "/verlauf",
        "zugaenge": "/zugaenge",
        "niemand": "/menschen?suche=qqq",
        "offen": "/menschen?ansicht=ergaenzen",
        "geburtstage": "/menschen?ansicht=geburtstage",
        "kreis": "/menschen?kreis=Waldo",
        "leerer_kreis": "/menschen?kreis=Thud",
        "jahrealt": f"/kontakt/{uid['thud']}",
        "verstorben": f"/kontakt/{uid['wim']}",
        "heute_kreis": "/?kreis=Waldo",
        "unbekannt": "/kontakt/gibtsnicht",
        "ohne_foto": z + "/foto",
    }
    return {name: http.get(pfad) for name, pfad in pfade.items()}


def ausloesen(http, v, uid: dict[str, str]) -> dict[str, object]:
    """Alle Meldungen, die sich durch Absenden eines Formulars auslösen lassen."""
    z = f"/kontakt/{uid['zora']}"

    def stand(wen="zora"):
        return v.kontakt(uid[wen])["stand"]

    def feld(**angaben):
        return http.post(z + "/feld", data={"stand": stand(), **angaben})

    def bearbeiten(**angaben):
        f = formular(http.get(z + "/bearbeiten").text)
        return http.post(z + "/bearbeiten", data=f | angaben)

    def konflikt():
        f = formular(http.get(z + "/bearbeiten").text)
        neu = {"verstorben": True, "geburtstag": "--05-06", "geschlecht": "", "kennengelernt_am": "2015"}
        v.aendern(uid["zora"], {**neu, "kreise": [], "todestag": "2020"}, None, "Phonix")
        antwort = http.post(z + "/bearbeiten", data=f)
        v.wiederherstellen(v.verlauf()[0]["id"], WER)
        return antwort

    def eintrag(**angaben):
        return http.post(z + "/eintrag", data=angaben, headers={"X-Teil": "person"})

    bild = io.BytesIO()
    Image.new("RGB", (9, 9), "red").save(bild, "JPEG")
    link = v.kontakt(uid["zora"])["eintraege"]["link"][0]
    return {
        "ohne_namen": http.post("/neu", data={}),
        "angelegt": http.post("/neu", data={"vorname": "Plonk"}),
        "gespeichert": bearbeiten(),
        "konflikt": konflikt(),
        "geburtstag": bearbeiten(tag="x"),
        "geburtsjahr": bearbeiten(jahr="90"),
        "geburtstag_unmoeglich": bearbeiten(tag="31", monat="2"),
        "steuerzeichen": bearbeiten(spitzname="a\x01"),
        "steuerzeichen_mehrzeilig": bearbeiten(notiz="a\x01"),
        "ueber_sich_selbst": bearbeiten(kennengelernt_ueber=uid["zora"]),
        "kontaktweg": bearbeiten(kontaktweg_wert="@a", kontaktweg_label=""),
        "datum": bearbeiten(todestag="Blip"),
        "feld_unbekannt": feld(feld="uid", wert="1"),
        "feld_konflikt": http.post(z + "/feld", data={"stand": "1", "feld": "notiz", "wert": "1"}),
        "eintrag_unbekannt": eintrag(art="Blip"),
        "eintrag_leer": eintrag(art="ereignis", titel=""),
        "eintrag_link": eintrag(art="link", titel="Blip", wert="Blip"),
        "eintrag_weg": eintrag(art="link", titel="Blip", wert="https://example.org", nummer="999"),
        "eintrag_konflikt": eintrag(art="link", titel="a", wert="b", nummer=str(link["id"]), stand="1"),
        "eintrag_konflikt2": eintrag(
            art="link", titel="Blip", wert="https://example.org", nummer=str(link["id"]), stand="1"
        ),
        "eintrag_entfernen": http.post(z + "/eintrag/999/entfernen"),
        "ergaenzt": http.post(
            f"/kontakt/{uid['vex']}/ergaenzen", data={"stand": stand("vex"), "kennengelernt": "Garply"}
        ),
        "uebersprungen": http.post(
            f"/kontakt/{uid['blip']}/ergaenzen", data={"stand": stand("blip"), "ueberspringen": "ja"}
        ),
        "foto_kaputt": http.post(z + "/foto", files={"foto": ("a.jpg", b"x", "image/jpeg")}),
        "foto": http.post(z + "/foto", files={"foto": ("a.jpg", bild.getvalue(), "image/jpeg")}),
        "foto_entfernt": http.post(z + "/foto", data={"entfernen": "ja"}),
        "foto_ohne_kontakt": http.post("/kontakt/weg/foto", data={"entfernen": "ja"}),
        "beziehung_selbst": http.post(z + "/beziehung", data={"person": uid["zora"], "art": "kind"}),
        "beziehung_art": http.post(z + "/beziehung", data={"person": uid["yan"], "art": "Blip"}),
        "beziehung_weg": http.post(z + "/beziehung", data={"person": "weg", "art": "kind"}),
        "beziehung_entfernen": http.post(z + "/beziehung/999/entfernen"),
        "verlauf_weg": http.post("/verlauf/999999/wiederherstellen"),
        "zurueckgenommen": http.post(f"/verlauf/{v.verlauf()[0]['id']}/wiederherstellen"),
        "zugang_ohne_namen": http.post("/zugaenge", data={"name": "", "art": "dav"}),
        "zugang_dav": http.post("/zugaenge", data={"name": "Sonde", "art": "dav"}),
        "zugang_api": http.post("/zugaenge", data={"name": "Sonde", "art": "api"}),
        "widerrufen": http.post("/zugaenge/1/widerrufen"),
        "geloescht": http.post(f"/kontakt/{uid['thud']}/loeschen"),
        "zu_gross": http.post(z + "/foto", content=b"x" * 20_000_001),
        "fremde_seite": http.post("/neu", headers={"Origin": "https://example.org"}),
        "anmeldung_abgelaufen": http.get("/anmelden/zurueck?state=1"),
        "abgemeldet": http.post("/abmelden"),
    }


def leer(http) -> dict[str, object]:
    """Was vor dem ersten Kontakt zu sehen ist."""
    pfade = ("/", "/menschen", "/netz", "/verlauf", "/zugaenge", "/menschen?ansicht=ergaenzen")
    pfade += ("/menschen?ansicht=geburtstage", "/neu")
    return {f"leer {p}": http.get(p) for p in pfade}
