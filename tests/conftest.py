import json
import re
import socket
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
import uvicorn
from playwright.sync_api import Error, sync_playwright

sys.path.insert(0, str(Path(__file__).parent))

from helpers import Device
from identity_provider import IdentityProvider

DURATIONS = Path(__file__).parent / "durations.json"
QUICK = 0.05  # seconds a test takes that isn't in DURATIONS: most tests without a browser take less


def pytest_addoption(parser):
    parser.addoption("--part", help="run only a share of the tests, for example 2/4 for the second of four")
    parser.addoption(
        "--store-durations",
        action="store_true",
        help=f"write how long the slower tests took to {DURATIONS.name}",
    )


def share(names: list[str], part: str, durations: dict[str, float]) -> set[str]:
    """The tests of part "2/4". The longest test goes to the part with the least to do so far, then the next
    one, so that all parts take about the same time. A test missing in `durations` counts as quick, new tests
    therefore need no entry. Every part has to come to the same result, ties are broken by name."""
    number, parts = map(int, part.split("/"))
    if not 1 <= number <= parts:
        raise pytest.UsageError(f"There is no part {part}.")
    loads, mine = [0.0] * parts, set()
    for name in sorted(names, key=lambda n: (-durations.get(n, QUICK), n)):
        least = loads.index(min(loads))
        loads[least] += durations.get(name, QUICK)
        if least == number - 1:
            mine.add(name)
    return mine


def pytest_collection_modifyitems(config, items):
    if part := config.getoption("part"):
        durations = json.loads(DURATIONS.read_text()) if DURATIONS.exists() else {}
        mine = share([i.nodeid for i in items], part, durations)
        config.hook.pytest_deselected(items=[i for i in items if i.nodeid not in mine])
        items[:] = [i for i in items if i.nodeid in mine]


def pytest_terminal_summary(terminalreporter, config):
    if not config.getoption("store_durations"):
        return
    taken = {}
    for report in (r for reports in terminalreporter.stats.values() for r in reports):
        if (name := getattr(report, "nodeid", None)) and hasattr(report, "duration"):
            taken[name] = taken.get(name, 0) + report.duration
    slow = {name: round(seconds, 1) for name, seconds in sorted(taken.items()) if seconds >= 0.3}
    DURATIONS.write_text(json.dumps(slow, indent=0, ensure_ascii=False) + "\n")
    terminalreporter.write_line(f"{len(slow)} slower tests written to {DURATIONS}")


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


@pytest.fixture(scope="session")
def chromium():
    """One browser for all tests of a process, starting it takes longer than most tests. Every test opens its
    own context in it, with cookies and storage of its own. Its event loop keeps running in the main thread,
    asyncio.run() therefore needs a thread of its own there (`run_async` in test_mcp.py)."""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


class Scripts:
    """Tabs with the scripts of the app but without the app: enough for code that only computes, such as the
    layout of the network. Starting the app and signing in took longer than most of these tests."""

    ORIGIN = "http://scripts.test"
    STATIC = Path(__file__).parents[1] / "src" / "peoplebase" / "static"

    def __init__(self, chromium):
        self.context = chromium.new_context(base_url=self.ORIGIN)
        self.context.route(f"{self.ORIGIN}/**", self._serve)
        self.tabs, self.errors = [], []

    def _serve(self, route):
        path = urlsplit(route.request.url).path
        file = self.STATIC / path.removeprefix("/static/")
        if path == "/":
            route.fulfill(body="<!doctype html><title>Scripts</title>", content_type="text/html")
        elif path.startswith("/static/") and file.is_file():
            route.fulfill(body=file.read_bytes(), content_type="text/javascript")
        else:
            route.fulfill(status=404)

    def tab(self, number=0):
        while len(self.tabs) <= number:
            page = self.context.new_page()
            page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: self.errors.append(str(e)))
            page.goto("/")
            self.tabs.append(page)
        return self.tabs[number]


@pytest.fixture(scope="session")
def _scripts(chromium):
    return Scripts(chromium)


@pytest.fixture
def scripts(_scripts):
    """Shared by the tests of a process. Every error message of a tab makes the test fail, as with `browser`."""
    _scripts.errors.clear()
    yield _scripts
    assert _scripts.errors == []


@pytest.fixture
def new_page(chromium):
    """Opens pages with options of their own and without the checks of `browser`, closed after the test."""
    pages = []

    def new(**options):
        pages.append(chromium.new_page(**options))
        return pages[-1]

    yield new
    for page in pages:
        page.context.close()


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


def _reserved_socket():
    """A socket on a free port. A server gets the socket itself: a port that is only looked up and bound
    later can be taken by a test running at the same time."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    return s


def _address(reserved):
    return f"http://127.0.0.1:{reserved.getsockname()[1]}"


def _free_port():
    """Only for a program of its own, which has to bind the port itself."""
    with _reserved_socket() as s:
        return s.getsockname()[1]


@contextmanager
def _running(app, reserved):
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", proxy_headers=False))
    thread = threading.Thread(target=server.run, args=([reserved],), daemon=True)
    thread.start()
    while not server.started:
        assert thread.is_alive()
        time.sleep(0.01)
    yield
    server.should_exit = True
    thread.join(10)


@pytest.fixture
def identity_provider():
    with _reserved_socket() as reserved:
        provider = IdentityProvider(_address(reserved))
        with _running(provider.app, reserved):
            yield provider


@pytest.fixture
def app_socket():
    """Where the app of `server` listens, known before it starts because the settings name the address."""
    with _reserved_socket() as reserved:
        yield reserved


@pytest.fixture
def settings(tmp_path, identity_provider, app_socket):
    from peoplebase.app import Settings

    return Settings(
        origin=_address(app_socket),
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
def server(settings, accounts, app_socket):
    """The whole app behind real HTTP."""
    from peoplebase.app import create_app

    with _running(create_app(settings, accounts), app_socket):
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
