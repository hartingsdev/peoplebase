import zipfile

import pytest

from peoplebase.app import Einstellungen
from peoplebase.cli import main

UMGEBUNG = {
    "ORIGIN": "https://peoplebase.example.org/",
    "OIDC_ISSUER": "https://id.example.org/o/k/",
    "OIDC_CLIENT_ID": "k",
    "OIDC_CLIENT_SECRET": "s",
}


def test_export_als_befehl(tmp_path, monkeypatch, verwaltung):
    verwaltung.anlegen({"vorname": "Anna"}, "Test")
    monkeypatch.setenv("DATEN", str(tmp_path))
    main(["export", str(tmp_path / "e.zip")])
    with zipfile.ZipFile(tmp_path / "e.zip") as z:
        assert z.read("kontakte.vcf").decode().count("BEGIN:VCARD") == 1


def test_einstellungen():
    e = Einstellungen.aus_umgebung(UMGEBUNG)
    assert e.origin == "https://peoplebase.example.org" and e.oidc_nutzer == ""


@pytest.mark.parametrize("fehler", [{"OIDC_ISSUER": ""}, {"ORIGIN": "http://peoplebase.example.org"}])
def test_unvollstaendige_oder_unsichere_einstellungen_brechen_ab(fehler):
    with pytest.raises(SystemExit):
        Einstellungen.aus_umgebung(UMGEBUNG | fehler)


def test_ohne_festgelegten_nutzer_kommt_niemand_hinein(einstellungen, dav, store, anmeldedienst):
    from dataclasses import replace

    import httpx
    from conftest import _laeuft

    from peoplebase.app import anwendung

    e = replace(einstellungen, oidc_nutzer="")
    with _laeuft(anwendung(e, dav, store), int(e.origin.rsplit(":", 1)[1])):
        antwort = httpx.get(e.origin + "/anmelden", follow_redirects=True)
        assert antwort.status_code == 403 and anmeldedienst.sub in antwort.text
        kopf = {"Authorization": "Bearer " + anmeldedienst.unterschreiben()}
        assert httpx.post(e.origin + "/mcp", json={}, headers=kopf).status_code == 401
