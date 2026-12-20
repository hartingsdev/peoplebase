import zipfile

import pytest

from peoplebase.app import Settings
from peoplebase.cli import main
from peoplebase.schema import STEPS

ENV = {
    "ORIGIN": "https://peoplebase.example.org/",
    "OIDC_ISSUER": "https://id.example.org/o/k/",
    "OIDC_CLIENT_ID": "k",
    "OIDC_CLIENT_SECRET": "s",
}


def test_export_as_a_command(tmp_path, monkeypatch, service):
    service.create({"first_name": "Anna"}, "Test")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    main(["export", str(tmp_path / "e.zip")])
    with zipfile.ZipFile(tmp_path / "e.zip") as z:
        assert z.read("contacts.vcf").decode().count("BEGIN:VCARD") == 1


def test_settings():
    e = Settings.from_env(ENV)
    assert e.origin == "https://peoplebase.example.org" and e.oidc_subject == ""


@pytest.mark.parametrize("error", [{"OIDC_ISSUER": ""}, {"ORIGIN": "http://peoplebase.example.org"}])
def test_incomplete_or_insecure_settings_abort(error):
    with pytest.raises(SystemExit):
        Settings.from_env(ENV | error)


def test_the_version_comes_from_the_image():
    assert (
        Settings.from_env(ENV).version
        == Settings.from_env(ENV | {"APP_VERSION": ""}).version
        == "development"
    )
    assert Settings.from_env(ENV | {"APP_VERSION": "1.0.0"}).version == "1.0.0"


def test_the_log_starts_with_both_versions(tmp_path, monkeypatch, capsys):
    started = []
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: started.append(k))
    for name, value in (ENV | {"APP_VERSION": "1.0.0", "DATA_DIR": str(tmp_path)}).items():
        monkeypatch.setenv(name, value)
    main(["serve"])
    assert capsys.readouterr().out == f"Peoplebase 1.0.0, database version {len(STEPS)}\n"
    assert len(started) == 1


def test_nobody_gets_in_without_a_configured_subject(settings, dav, store, identity_provider):
    from dataclasses import replace

    import httpx
    from conftest import _running

    from peoplebase.app import create_app

    e = replace(settings, oidc_subject="")
    with _running(create_app(e, dav, store), int(e.origin.rsplit(":", 1)[1])):
        response = httpx.get(e.origin + "/login", follow_redirects=True)
        assert response.status_code == 403 and identity_provider.sub in response.text
        headers = {"Authorization": "Bearer " + identity_provider.sign()}
        assert httpx.post(e.origin + "/mcp", json={}, headers=headers).status_code == 401
