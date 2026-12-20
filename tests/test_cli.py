import base64
import os
import socket
import subprocess
import sys
import time
import zipfile

import pytest
from conftest import _free_port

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


def test_stopping_does_not_wait_for_a_stuck_device(tmp_path, store):
    """Docker sends SIGTERM and kills what is still there after a while, perhaps in the middle of writing."""
    port, password = _free_port(), store.create_key("Phone", "dav")
    command = [sys.executable, "-c", "from peoplebase.cli import main; main()", "serve", "--port", str(port)]
    service = subprocess.Popen(command, env=os.environ | ENV | {"DATA_DIR": str(tmp_path)})
    try:
        while True:
            try:
                device = socket.create_connection(("127.0.0.1", port))
                break
            except ConnectionRefusedError:
                assert service.poll() is None
                time.sleep(0.05)
        login = base64.b64encode(f"me:{password}".encode()).decode()
        head = f"PUT /dav/me/contacts/a.vcf HTTP/1.1\r\nHost: x\r\nAuthorization: Basic {login}\r\n"
        with device:
            device.sendall(f"{head}Content-Type: text/vcard\r\nContent-Length: 5000\r\n\r\nBEGIN".encode())
            time.sleep(0.5)
            service.terminate()
            assert service.wait(10) == 0
    finally:
        service.kill()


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
