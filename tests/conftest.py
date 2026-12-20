import socket
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn

sys.path.insert(0, str(Path(__file__).parent))

from helpers import Geraet
from identity_provider import Anmeldedienst


@pytest.fixture
def sprache():
    """Die meisten Tests prüfen die deutschen Texte. Wer Englisch will, überschreibt diese Vorgabe."""
    return "de"


@pytest.fixture(autouse=True)
def _eingestellte_sprache(sprache):
    from peoplebase.i18n import STANDARD, waehlen

    waehlen(sprache)
    yield
    waehlen(STANDARD)


@pytest.fixture
def store(tmp_path, sprache, _eingestellte_sprache):
    from peoplebase.store import Store

    store = Store(tmp_path)
    store.sprache_setzen(sprache)
    return store


@pytest.fixture
def dav(tmp_path, store):
    from peoplebase.dav import Dav

    return Dav(tmp_path, store)


@pytest.fixture
def pc(dav, store):
    return Geraet(dav, store.schluessel_anlegen("eM Client", "dav"))


@pytest.fixture
def handy(dav, store):
    return Geraet(dav, store.schluessel_anlegen("Handy", "dav"))


@pytest.fixture
def verwaltung(dav, store):
    from peoplebase.service import Verwaltung

    return Verwaltung(dav, store)


def _freier_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def _laeuft(app, port):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    faden = threading.Thread(target=server.run, daemon=True)
    faden.start()
    while not server.started:
        assert faden.is_alive()
        time.sleep(0.01)
    yield
    server.should_exit = True
    faden.join(10)


@pytest.fixture
def anmeldedienst():
    port = _freier_port()
    dienst = Anmeldedienst(f"http://127.0.0.1:{port}")
    with _laeuft(dienst.app, port):
        yield dienst


@pytest.fixture
def einstellungen(tmp_path, anmeldedienst):
    from peoplebase.app import Einstellungen

    return Einstellungen(
        origin=f"http://127.0.0.1:{_freier_port()}",
        daten=tmp_path,
        oidc_issuer=anmeldedienst.issuer,
        oidc_client_id=anmeldedienst.client_id,
        oidc_client_secret=anmeldedienst.client_secret,
        oidc_nutzer=anmeldedienst.sub,
    )


@pytest.fixture
def server(einstellungen, dav, store):
    """Die ganze Anwendung hinter echtem HTTP."""
    from peoplebase.app import anwendung

    with _laeuft(anwendung(einstellungen, dav, store), int(einstellungen.origin.rsplit(":", 1)[1])):
        yield einstellungen.origin


@pytest.fixture
def gast(server):
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as c:
        yield c


@pytest.fixture
def ich(gast):
    antwort = gast.get("/anmelden")
    assert antwort.status_code == 200 and antwort.url.path == "/"
    return gast
