import zipfile

import pytest
from test_monica import sicherung

from kontakte.app import Einstellungen
from kontakte.cli import main

UMGEBUNG = {
    "ORIGIN": "https://kontakte.example.org/",
    "OIDC_ISSUER": "https://id.example.org/o/k/",
    "OIDC_CLIENT_ID": "k",
    "OIDC_CLIENT_SECRET": "s",
}


def test_probelauf_schreibt_nichts_erst_der_schalter(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATEN", str(tmp_path / "daten"))
    datei = tmp_path / "monica.sql"
    datei.write_text(sicherung())
    main(["monica", str(datei)])
    ausgabe = capsys.readouterr().out
    assert "Kontakte: 3" in ausgabe and "Probelauf" in ausgabe
    assert not (tmp_path / "daten").exists()

    main(["monica", str(datei), "--schreiben"])
    assert "Übernommen und geprüft" in capsys.readouterr().out
    main(["export", str(tmp_path / "e.zip")])
    with zipfile.ZipFile(tmp_path / "e.zip") as z:
        assert z.read("kontakte.vcf").decode().count("BEGIN:VCARD") == 3


def test_einstellungen():
    e = Einstellungen.aus_umgebung(UMGEBUNG)
    assert e.origin == "https://kontakte.example.org" and e.oidc_nutzer == ""


@pytest.mark.parametrize("fehler", [{"OIDC_ISSUER": ""}, {"ORIGIN": "http://kontakte.example.org"}])
def test_unvollstaendige_oder_unsichere_einstellungen_brechen_ab(fehler):
    with pytest.raises(SystemExit):
        Einstellungen.aus_umgebung(UMGEBUNG | fehler)


def test_ohne_festgelegten_nutzer_kommt_niemand_hinein(einstellungen, dav, store, anmeldedienst):
    from dataclasses import replace

    import httpx
    from conftest import _laeuft

    from kontakte.app import anwendung

    e = replace(einstellungen, oidc_nutzer="")
    with _laeuft(anwendung(e, dav, store), int(e.origin.rsplit(":", 1)[1])):
        antwort = httpx.get(e.origin + "/anmelden", follow_redirects=True)
        assert antwort.status_code == 403 and anmeldedienst.sub in antwort.text
        kopf = {"Authorization": "Bearer " + anmeldedienst.unterschreiben()}
        assert httpx.post(e.origin + "/mcp", json={}, headers=kopf).status_code == 401
