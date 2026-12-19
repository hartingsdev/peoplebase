import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from hilfen import Geraet  # noqa: E402


@pytest.fixture
def store(tmp_path):
    from kontakte.store import Store

    return Store(tmp_path)


@pytest.fixture
def dav(tmp_path, store):
    from kontakte.dav import Dav

    return Dav(tmp_path, store)


@pytest.fixture
def pc(dav, store):
    return Geraet(dav, store.schluessel_anlegen("eM Client", "dav"))


@pytest.fixture
def handy(dav, store):
    return Geraet(dav, store.schluessel_anlegen("Handy", "dav"))


@pytest.fixture
def verwaltung(dav, store):
    from kontakte.service import Verwaltung

    return Verwaltung(dav, store)
