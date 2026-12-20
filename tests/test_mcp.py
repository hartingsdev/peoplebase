"""Was eine KI über die MCP-Schnittstelle sehen und tun kann, über echtes HTTP."""

import asyncio
import json
import time
from contextlib import asynccontextmanager

import httpx
import httpx2
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


@asynccontextmanager
async def verbunden(server, token):
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=10) as http,
        Client(streamable_http_client(server + "/mcp", http_client=http)) as client,
    ):
        yield client


def ki(server, token, *aufrufe):
    """Führt Aufrufe nacheinander aus. Ein Aufruf darf aus den bisherigen Ergebnissen gebaut werden."""

    async def los():
        async with verbunden(server, token) as client:
            ergebnisse = []
            for aufruf in aufrufe:
                name, angaben = aufruf(ergebnisse) if callable(aufruf) else aufruf
                r = await client.call_tool(name, angaben)
                text = "".join(c.text for c in r.content)
                daten = r.structured_content or {}
                ergebnisse.append(f"FEHLER {text}" if r.is_error else daten.get("result", daten))
            return ergebnisse

    return asyncio.run(los())


def status(server, token):
    kopf = {"Accept": "application/json, text/event-stream"}
    if token:
        kopf["Authorization"] = f"Bearer {token}"
    frage = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    return httpx.post(server + "/mcp", json=frage, headers=kopf)


@pytest.fixture
def schluessel(store):
    return store.schluessel_anlegen("Assistent", "api")


def test_anlegen_verknuepfen_und_nachschlagen(server, schluessel, pc):
    e = ki(
        server,
        schluessel,
        ("kontakt_anlegen", {"felder": {"vorname": "Anna", "nachname": "Muster", "geburtstag": "--05-06"}}),
        ("kontakt_anlegen", {"felder": {"vorname": "Ben", "telefone": [{"wert": "1", "label": "Mobil"}]}}),
        lambda e: ("beziehung_setzen", {"person": e[1]["uid"], "art": "kind", "von": e[0]["uid"]}),
        ("kontakte_suchen", {"suche": "muster"}),
        lambda e: ("kontakt_lesen", {"uid": e[3][0]["uid"]}),
    )
    assert [k["name"] for k in e[3]] == ["Anna Muster"]
    assert [(b["name"], b["bezeichnung"]) for b in e[4]["beziehungen"]] == [("Ben", "Kind")]
    assert len(pc.kontakte()) == 2 and len(pc.termine()) == 1


def test_aendern_braucht_den_aktuellen_stand(server, schluessel, verwaltung):
    uid = verwaltung.anlegen({"vorname": "Anna"}, "Test")
    stand = verwaltung.kontakt(uid)["stand"]
    gut, alt = ki(
        server,
        schluessel,
        ("kontakt_aendern", {"uid": uid, "stand": stand, "felder": {"kennengelernt": "Chor"}}),
        ("kontakt_aendern", {"uid": uid, "stand": stand, "felder": {"kennengelernt": "Sport"}}),
    )
    assert gut["kennengelernt"] == "Chor"
    assert alt.startswith("FEHLER") and "inzwischen geändert" in alt
    assert verwaltung.verlauf(uid)[0]["wer"] == "Assistent"


def test_loeschen_braucht_den_richtigen_namen_und_laesst_sich_zuruecknehmen(server, schluessel, verwaltung):
    uid = verwaltung.anlegen({"vorname": "Anna", "nachname": "Muster"}, "Test")
    (falsch,) = ki(server, schluessel, ("kontakt_loeschen", {"uid": uid, "name_zur_bestaetigung": "Ben"}))
    assert falsch.startswith("FEHLER") and len(verwaltung.liste()) == 1
    ki(server, schluessel, ("kontakt_loeschen", {"uid": uid, "name_zur_bestaetigung": "Anna Muster"}))
    assert verwaltung.liste() == []
    ki(
        server,
        schluessel,
        ("verlauf", {"uid": uid}),
        lambda e: ("wiederherstellen", {"verlauf_id": e[0][0]["id"]}),
    )
    assert len(verwaltung.liste()) == 1


def test_eintraege_anlegen_aendern_entfernen(server, schluessel, verwaltung):
    uid = verwaltung.anlegen({"vorname": "Anna"}, "Test")

    def eintrag(e, nr=0):
        return e[nr]["eintraege"]["geschenk"][0]

    e = ki(
        server,
        schluessel,
        ("eintrag_setzen", {"uid": uid, "art": "geschenk", "angaben": {"titel": "Buch", "wert": "20 €"}}),
        lambda e: (
            "eintrag_setzen",
            {
                "uid": uid,
                "art": "geschenk",
                "angaben": {"titel": "Buch", "erledigt": True},
                "eintrag_id": eintrag(e)["id"],
                "stand": eintrag(e)["stand"],
            },
        ),
        lambda e: ("eintrag_entfernen", {"uid": uid, "eintrag_id": eintrag(e)["id"]}),
        ("kontakt_lesen", {"uid": uid}),
    )
    assert eintrag(e, 1)["erledigt"] is True and e[3]["eintraege"]["geschenk"] == []


def test_verstaendliche_fehler(server, schluessel):
    a, b = ki(
        server,
        schluessel,
        ("kontakt_lesen", {"uid": "gibtsnicht"}),
        ("kontakt_anlegen", {"felder": {"vorname": "A", "geburtstag": "6. Mai"}}),
    )
    assert "gibt es nicht" in a and "JJJJ-MM-TT" in b


def test_lesender_schluessel_darf_nur_lesen(server, store, verwaltung):
    uid = verwaltung.anlegen({"vorname": "Anna"}, "Test")
    stand = verwaltung.kontakt(uid)["stand"]
    nur_lesen = store.schluessel_anlegen("Leser", "api-lesen")
    e = ki(
        server,
        nur_lesen,
        ("kontakte_suchen", {}),
        ("geburtstage", {}),
        ("verlauf", {}),
        ("kontakt_anlegen", {"felder": {"vorname": "Ben"}}),
        ("kontakt_aendern", {"uid": uid, "stand": stand, "felder": {"notiz": "x"}}),
        ("kontakt_loeschen", {"uid": uid, "name_zur_bestaetigung": "Anna"}),
        ("beziehung_setzen", {"person": uid, "art": "freund", "von": uid}),
        ("beziehung_entfernen", {"beziehung_id": 1}),
        ("eintrag_setzen", {"uid": uid, "art": "notiz", "angaben": {"text": "x"}}),
        ("eintrag_entfernen", {"uid": uid, "eintrag_id": 1}),
        ("wiederherstellen", {"verlauf_id": 1}),
    )
    assert [k["name"] for k in e[0]] == ["Anna"]
    assert all(str(x).startswith("FEHLER") and "nur lesen" in x for x in e[3:])
    assert [k["name"] for k in verwaltung.liste()] == ["Anna"]


def test_werkzeuge_sind_als_lesend_oder_aendernd_gekennzeichnet(server, schluessel):
    async def los():
        async with verbunden(server, schluessel) as client:
            return {t.name: t.annotations.read_only_hint for t in (await client.list_tools()).tools}

    lesend = {name for name, nur_lesen in asyncio.run(los()).items() if nur_lesen}
    assert lesend == {"kontakte_suchen", "kontakt_lesen", "geburtstage", "verlauf", "zu_ergaenzen"}


# --- Anmeldung ---


def test_ohne_anmeldung_geht_nichts_und_der_weg_zu_oauth_wird_genannt(server, anmeldedienst):
    antwort = status(server, None)
    assert antwort.status_code == 401
    assert "resource_metadata" in antwort.headers["WWW-Authenticate"]
    angaben = httpx.get(server + "/.well-known/oauth-protected-resource/mcp").json()
    assert angaben["resource"] == server + "/mcp"
    assert angaben["authorization_servers"] == [anmeldedienst.issuer]


def test_oauth_token_des_besitzers_darf_alles(server, anmeldedienst, verwaltung):
    ki(server, anmeldedienst.unterschreiben(), ("kontakt_anlegen", {"felder": {"vorname": "Anna"}}))
    assert verwaltung.verlauf()[0]["wer"] == "KI (OAuth)"


@pytest.mark.parametrize(
    "fehler",
    [
        {"sub": "jemand-anderes"},
        {"aud": "andere-app"},
        {"iss": "https://boese.example/"},
        {"exp": int(time.time()) - 120},
        {"at_hash": "x"},  # ein ID-Token ist kein Zugriffstoken
        {"nonce": "x"},
        {"schluessel": rsa.generate_private_key(public_exponent=65537, key_size=2048)},
    ],
    ids=lambda f: next(iter(f)),
)
def test_falsche_oauth_tokens_werden_abgelehnt(server, anmeldedienst, fehler):
    assert status(server, anmeldedienst.unterschreiben(**fehler)).status_code == 401


def test_app_passwort_und_widerrufener_schluessel_gelten_nicht(server, store, schluessel):
    assert status(server, store.schluessel_anlegen("Handy", "dav")).status_code == 401
    store.schluessel_widerrufen(next(k["id"] for k in store.schluessel() if k["name"] == "Assistent"))
    assert status(server, schluessel).status_code == 401


def test_ergebnis_ist_gueltiges_json(server, schluessel, verwaltung):
    verwaltung.anlegen({"vorname": "Änne"}, "Test")
    (liste,) = ki(server, schluessel, ("kontakte_suchen", {}))
    assert "Änne" in json.dumps(liste, ensure_ascii=False)
