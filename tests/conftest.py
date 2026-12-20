import re
import socket
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import Error

sys.path.insert(0, str(Path(__file__).parent))

from helpers import Device
from identity_provider import IdentityProvider


def pytest_addoption(parser):
    parser.addoption("--part", help="run only a share of the tests, for example 2/4 for the second of four")


def share(names: list[str], part: str) -> set[str]:
    """Every fourth test for "2/4", starting with the second. This spreads the slow browser tests evenly, and
    new tests belong to a part by themselves. Sorted, because all parts have to count in the same order."""
    number, parts = map(int, part.split("/"))
    if not 1 <= number <= parts:
        raise pytest.UsageError(f"There is no part {part}.")
    return set(sorted(names)[number - 1 :: parts])


def pytest_collection_modifyitems(config, items):
    if part := config.getoption("part"):
        mine = share([i.nodeid for i in items], part)
        config.hook.pytest_deselected(items=[i for i in items if i.nodeid not in mine])
        items[:] = [i for i in items if i.nodeid in mine]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """When a browser test fails, test-results/ shows what was on the page."""
    report = yield
    if report.when == "call" and report.failed and (page := item.funcargs.get("browser")):
        folder = item.config.rootpath / "test-results"
        folder.mkdir(exist_ok=True)
        name = re.sub(r"[^\w-]+", "_", item.nodeid.removeprefix("tests/"))[:150]
        try:
            page.screenshot(path=folder / f"{name}.png", full_page=True)
            (folder / f"{name}.html").write_text(page.content())
        except Error as error:  # the browser itself may be what failed, the report is more important
            report.sections.append(("No picture of the page", str(error)))
    return report


@pytest.fixture
def language():
    """Tests run in the default language. Whoever needs German overrides this."""
    return "en"


@pytest.fixture(autouse=True)
def _set_language(language):
    from peoplebase.i18n import DEFAULT, select_language

    select_language(language)
    yield
    select_language(DEFAULT)


@pytest.fixture
def store(tmp_path, language, _set_language):
    from peoplebase.store import Store

    store = Store(tmp_path)
    store.set_language(language)
    return store


@pytest.fixture
def dav(tmp_path, store):
    from peoplebase.dav import Dav

    return Dav(tmp_path, store)


@pytest.fixture
def pc(dav, store):
    return Device(dav, store.create_key("eM Client", "dav"))


@pytest.fixture
def phone(dav, store):
    return Device(dav, store.create_key("Phone", "dav"))


@pytest.fixture
def service(dav, store):
    from peoplebase.service import ContactService

    return ContactService(dav, store)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def _running(app, port):
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", proxy_headers=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        assert thread.is_alive()
        time.sleep(0.01)
    yield
    server.should_exit = True
    thread.join(10)


@pytest.fixture
def identity_provider():
    port = _free_port()
    provider = IdentityProvider(f"http://127.0.0.1:{port}")
    with _running(provider.app, port):
        yield provider


@pytest.fixture
def settings(tmp_path, identity_provider):
    from peoplebase.app import Settings

    return Settings(
        origin=f"http://127.0.0.1:{_free_port()}",
        data_dir=tmp_path,
        oidc_issuer=identity_provider.issuer,
        oidc_client_id=identity_provider.client_id,
        oidc_client_secret=identity_provider.client_secret,
        version="1.2.3",
    )


@pytest.fixture
def accounts(tmp_path, dav, store, identity_provider):
    """With one account, the one of the fixtures above. It belongs to whoever signs in first."""
    from peoplebase.accounts import Account, Accounts, account_id

    accounts = Accounts(tmp_path)
    owner = account_id(identity_provider.sub)
    accounts._accounts[owner] = Account(owner, store, dav)
    return accounts


@pytest.fixture
def server(settings, accounts):
    """The whole app behind real HTTP."""
    from peoplebase.app import create_app

    with _running(create_app(settings, accounts), int(settings.origin.rsplit(":", 1)[1])):
        yield settings.origin


@pytest.fixture
def guest(server):
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as c:
        yield c


@pytest.fixture
def me(guest):
    response = guest.get("/login")
    assert response.status_code == 200 and response.url.path == "/"
    return guest
