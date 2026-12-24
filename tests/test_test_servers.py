"""Tests run at the same time, therefore nobody else may take the port of a test server before it starts."""

import socket
from contextlib import suppress
from urllib.parse import urlsplit

import conftest
import httpx
import pytest


@pytest.fixture
def other_worker():
    """Tries to take the port of an address, and keeps it if it gets it."""
    with socket.socket() as s:

        def take(address):
            with suppress(OSError):
                s.bind(("127.0.0.1", urlsplit(address).port))

        yield take


def test_the_identity_provider_keeps_its_port(request, monkeypatch, other_worker):
    class Interrupted(conftest.IdentityProvider):
        def __init__(self, address):
            other_worker(address)  # between the choice of the port and the start of the server
            super().__init__(address)

    monkeypatch.setattr(conftest, "IdentityProvider", Interrupted)
    provider = request.getfixturevalue("identity_provider")
    assert httpx.get(provider.issuer + ".well-known/openid-configuration").status_code == 200


def test_the_app_keeps_its_port(request, settings, other_worker):
    other_worker(settings.origin)
    assert httpx.get(request.getfixturevalue("server") + "/login").status_code == 303
