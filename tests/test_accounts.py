"""Several people in one installation. Nobody sees or changes anything of somebody else, on no way in."""

import io
import sqlite3
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx
import pytest
from test_interface import browser  # noqa: F401
from test_mcp import call_tools, status

from peoplebase.accounts import Accounts
from peoplebase.cli import main


@pytest.fixture
def ben(server, identity_provider, me):
    """Signed in as somebody else. `me` is the owner from the other tests and signed in before."""
    identity_provider.sub, identity_provider.name = "ben", "Ben Beispiel"
    identity_provider.username = "ben.b"
    with httpx.Client(base_url=server, follow_redirects=True, headers={"Origin": server}) as client:
        assert client.get("/login").url.path == "/"
        identity_provider.sub = "the-owner"
        yield client


def add(client, name):
    assert client.post("/new", data={"first_name": name}).status_code == 200


def dav(server, password, method="PROPFIND", path="/dav/me/contacts/", **more):
    return httpx.request(method, server + path, auth=("me", password), headers={"Depth": "1"}, **more)


CARD = "BEGIN:VCARD\r\nVERSION:3.0\r\nUID:{0}\r\nFN:{0}\r\nN:;{0};;;\r\nEND:VCARD\r\n"


def test_everyone_has_contacts_of_their_own(me, ben, service, accounts):
    add(me, "Anna")
    add(ben, "Zacharias")
    assert "Anna" in me.get("/people").text and "Zacharias" not in me.get("/people").text
    assert "Zacharias" in ben.get("/people").text and "Anna" not in ben.get("/people").text
    assert [k["name"] for k in service.contacts()] == ["Anna"]
    assert [k["name"] for k in accounts.known("ben").service.contacts()] == ["Zacharias"]


def test_addresses_of_somebody_else_lead_nowhere(me, ben, service, store):
    add(me, "Anna")
    uid = service.contacts()[0]["uid"]
    key = store.create_key("Phone", "dav")
    number = service.history()[0]["id"]
    store.add_conflict(uid, "Phone", CARD.format(uid), None)
    pages = (
        f"/contacts/{uid}",
        f"/contacts/{uid}/edit",
        f"/contacts/{uid}/photo",
        f"/contacts/{uid}/conflicts/1",
    )
    for page in pages:
        assert ben.get(page).status_code == 404, page
    for form in (
        f"/contacts/{uid}/delete",
        f"/contacts/{uid}/erase",
        f"/contacts/{uid}/conflicts/1",
        f"/history/{number}/restore",
        "/settings/access/1/renew",
        "/settings/access/1/revoke",
    ):
        ben.post(form, data={"field": "job", "value": "x", "version": "x"})
    assert [k["job"] for k in service.contacts()] == [""]
    assert store.check_key(key, "dav") and len(store.conflicts()) == 1
    assert "Anna" not in ben.get("/history").text and "Anna" not in ben.get("/about").text


def test_promises_of_somebody_else_stay_theirs(me, ben, service):
    add(me, "Anna")
    uid = service.contacts()[0]["uid"]
    service.set_entry(uid, "promise", {"title": "Send the photos"}, "Test")
    number = service.promises()[0]["id"]
    assert "Send the photos" not in ben.get("/promises").text + ben.get("/").text
    assert ben.post(f"/contacts/{uid}/entries/{number}/done", data={"done": "yes"}).status_code == 404
    assert service.promises()


def test_the_calendar_shows_only_the_own_birthdays(me, ben, service):
    service.create({"first_name": "Anna", "birthday": "1990-05-06"}, "Test")
    assert "Anna" in me.get("/calendar", params={"month": "2030-05"}).text
    assert "Anna" not in ben.get("/calendar", params={"month": "2030-05"}).text


def test_the_session_of_one_account_does_not_open_another(me, ben, accounts):
    secret = accounts.known("ben").store.start_session("ben", timedelta(days=1))
    assert accounts.known("the-owner").store.session_subject(secret) is None


def test_signing_out_ends_only_the_own_session(me, ben):
    ben.post("/logout")
    assert ben.get("/people", follow_redirects=False).headers["location"] == "/login"
    assert me.get("/people", follow_redirects=False).status_code == 200


def test_changing_the_account_in_the_same_browser(me, identity_provider):
    add(me, "Anna")
    identity_provider.sub = "ben"
    assert me.get("/login").url.path == "/"
    assert "Anna" not in me.get("/people").text


def test_a_new_secret_is_shown_only_in_its_own_account(me, ben):
    me.post("/settings", data={"name": "Fridge", "kind": "dav"}, follow_redirects=False)
    assert "Fridge" not in ben.get("/settings").text
    assert "Fridge" in me.get("/settings").text


def test_devices_reach_only_the_account_of_their_password(server, me, ben, store, accounts):
    other = accounts.known("ben")
    for s, name in ((store, "Anna"), (other.store, "Zacharias")):
        password = s.create_key("Phone", "dav")
        card = CARD.format(name)
        assert dav(server, password, "PUT", f"/dav/me/contacts/{name}.vcf", content=card).status_code == 201
        assert f"{name}.vcf" in dav(server, password).text
        missing = {"Anna": "Zacharias", "Zacharias": "Anna"}[name]
        assert f"{missing}.vcf" not in dav(server, password).text
        assert dav(server, password, "GET", f"/dav/me/contacts/{missing}.vcf").status_code == 404
    assert [k["name"] for k in other.service.contacts()] == ["Zacharias"]
    assert other.service.history()[0]["actor"] == "Phone"
    assert dav(server, "wrong").status_code == 401


def test_agents_reach_only_the_account_of_their_key(server, me, ben, store, service, accounts):
    theirs = accounts.known("ben").store.create_key("Bot", "api")
    mine = store.create_key("Bot", "api")
    call_tools(server, mine, ("create_contact", {"fields": {"first_name": "Anna"}}))
    call_tools(server, theirs, ("create_contact", {"fields": {"first_name": "Zacharias"}}))
    (found,) = call_tools(server, theirs, ("search_contacts", {}))
    assert [k["name"] for k in found] == ["Zacharias"]
    (found,) = call_tools(server, theirs, ("get_contact", {"uid": service.contacts()[0]["uid"]}))
    assert found.startswith("ERROR")


def test_oauth_tokens_belong_to_the_account_of_their_subject(server, me, ben, identity_provider, accounts):
    token = identity_provider.sign(sub="ben")
    call_tools(server, token, ("create_contact", {"fields": {"first_name": "Zacharias"}}))
    assert [k["name"] for k in accounts.known("ben").service.contacts()] == ["Zacharias"]
    assert accounts.known("the-owner").service.contacts() == []


def test_an_account_begins_in_the_browser_not_with_an_agent(server, identity_provider, accounts):
    assert status(server, identity_provider.sign(sub="nobody-yet")).status_code == 401
    assert accounts.known("nobody-yet") is None


def test_many_at_the_same_time_stay_apart(server, me, ben, store, accounts):
    """The current account must not slip from one request into another."""
    other = accounts.known("ben")
    for n in range(3):
        add(me, f"Anna{n}")
        add(ben, f"Zacharias{n}")
    other.store.set_language("de")
    keys = {"Anna": store.create_key("Bot", "api"), "Zacharias": other.store.create_key("Bot", "api")}
    passwords = {"Anna": store.create_key("P", "dav"), "Zacharias": other.store.create_key("P", "dav")}
    clients = {"Anna": me, "Zacharias": ben}
    barrier = threading.Barrier(8)

    def look(n):
        name, foreign = (("Anna", "Zacharias"), ("Zacharias", "Anna"))[n % 2]
        barrier.wait()
        for _ in range(6):
            page = clients[name].get("/people").text
            assert name in page and foreign not in page
            assert ('lang="de"' in page.split(">", 2)[1]) == (name == "Zacharias")
            (found,) = call_tools(server, keys[name], ("search_contacts", {}))
            assert {k["name"][:-1] for k in found} == {name}
            names = dav(server, passwords[name], "REPORT", content=QUERY).text
            assert name in names and foreign not in names

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(look, range(8)))


QUERY = (
    '<CR:addressbook-query xmlns:D="DAV:" xmlns:CR="urn:ietf:params:xml:ns:carddav">'
    "<D:prop><CR:address-data/></D:prop></CR:addressbook-query>"
)


def test_everyone_has_a_language_of_their_own(me, ben, accounts):
    ben.post("/language", data={"language": "de"})
    assert 'lang="de"' in ben.get("/people").text[:200]
    assert 'lang="en"' in me.get("/people").text[:200]
    ben.post("/logout")
    assert 'lang="de"' in ben.get("/login/callback").text[:200]  # the browser remembers it
    # It also counts for what no page shows: messages to agents and the birthday calendar.
    assert accounts.known("ben").store.language == "de"


def test_everyone_chooses_their_own_map_service(me, ben, accounts, store):
    ben.post("/settings/map", data={"map_service": "apple"})
    assert accounts.known("ben").store.map_service == "apple"
    assert store.map_service == "ask" and 'value="ask" selected' in me.get("/settings").text


def test_the_export_contains_only_the_own_account(server, me, ben, store, accounts):
    add(me, "Anna")
    add(ben, "Zacharias")
    key = accounts.known("ben").store.create_key("Script", "api-read")
    by_key = httpx.get(server + "/export", headers={"Authorization": f"Bearer {key}"})
    for response in (ben.get("/export"), by_key):
        with zipfile.ZipFile(io.BytesIO(response.content)) as z:
            everything = b"".join(z.read(n) for n in z.namelist())
        assert b"Zacharias" in everything and b"Anna" not in everything


def test_the_settings_say_who_is_signed_in(ben):
    assert "Ben Beispiel" in ben.get("/settings").text


def test_accounts_are_still_there_after_a_restart(tmp_path):
    first = Accounts(tmp_path)
    key = first.open("a/../b", "Anna Muster").store.create_key("Phone", "dav")
    first.open("ben").service.create({"first_name": "Zacharias"}, "Test")
    again = Accounts(tmp_path)
    assert again.with_key(key, "dav")[0].store.name == "Anna Muster"
    assert len(again.known("ben").service.contacts()) == 1 and again.known("nobody") is None
    # The ID comes from outside. It never becomes part of a path as it is.
    assert all(f.name.isalnum() for f in (tmp_path / "accounts").iterdir())


def test_the_export_command_asks_which_account(tmp_path, monkeypatch):
    accounts = Accounts(tmp_path)
    accounts.open("the-owner", "Anna Muster").service.create({"first_name": "Anna"}, "Test")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    main(["export", str(tmp_path / "one.zip")])
    other = accounts.open("ben", "Ben Beispiel")
    with pytest.raises(SystemExit, match=f"{other.id}  Ben Beispiel"):
        main(["export", str(tmp_path / "two.zip")])
    main(["export", str(tmp_path / "two.zip"), "--account", other.id])
    with zipfile.ZipFile(tmp_path / "two.zip") as z:
        assert b"Anna" not in z.read("contacts.vcf")


def test_changing_the_person_ends_the_session_before(server, me, identity_provider):
    """Otherwise an old cookie, or a slow response that sets it again, would open the old account."""
    add(me, "Anna")
    before = dict(me.cookies)
    identity_provider.sub = "ben"
    assert me.get("/login").url.path == "/"
    old = httpx.get(server + "/people", cookies=before)
    assert old.headers.get("location") == "/login" and "Anna" not in old.text


def test_a_busy_account_does_not_stop_the_others(server, me, ben, accounts):
    with sqlite3.connect(accounts.known("ben").store.file, isolation_level=None) as db:
        db.execute("BEGIN EXCLUSIVE")
        with ThreadPoolExecutor(1) as pool:
            waiting = pool.submit(ben.get, "/people", timeout=30)
            time.sleep(0.3)
            assert me.get("/people", timeout=5).status_code == 200
            assert not waiting.done()
            db.execute("ROLLBACK")
            assert waiting.result().status_code == 200
    db.close()


def test_a_damaged_account_does_not_stop_the_others(tmp_path):
    accounts = Accounts(tmp_path)
    first, last = sorted((accounts.open("ben"), accounts.open("the-owner")), key=lambda a: a.id)
    key = last.store.create_key("Phone", "dav")
    first.store.file.write_bytes(b"damaged" * 1000)
    assert accounts.with_key(key, "dav")[0] is last
    with pytest.raises(sqlite3.Error):  # it may be one of the damaged account, so it isn't called wrong
        accounts.with_key("unknown", "dav")
    again = Accounts(tmp_path)
    assert [a.id for a in again.all()] == [last.id]
    with pytest.raises(sqlite3.Error):  # no empty account in its place
        again.open("ben" if first.id == accounts.known("ben").id else "the-owner")


def test_only_folders_of_accounts_are_accounts(tmp_path):
    accounts = Accounts(tmp_path)
    account = accounts.open("ben")
    key = account.store.create_key("Phone", "dav")
    folder = accounts.folder / account.id
    folder.rename(folder.with_name(f"{folder.name}.removed"))
    (accounts.folder / "lost+found").mkdir()
    again = Accounts(tmp_path)
    assert again.all() == [] and again.with_key(key, "dav") is None


def test_an_interrupted_action_is_completed_at_the_start(tmp_path, monkeypatch):
    """Not only when somebody opens a page: until then the devices would see one half of it."""
    account = Accounts(tmp_path).open("ben")
    keep, other = (account.service.create({"first_name": n}, "Test") for n in ("Anna", "Bert"))

    def cut(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(account.dav, "delete", cut)
        account.service.merge(keep, other, {"first_name": "Anna"}, "Test")
    assert len(account.dav.cards()) == 2
    assert len(Accounts(tmp_path).open("ben").dav.cards()) == 1


@pytest.mark.parametrize("sub", ["", " ", "\ud800"])
def test_an_unusable_id_is_nobody(server, identity_provider, accounts, sub):
    """Everyone with an empty ID would share one account."""
    identity_provider.sub = sub
    before = len(accounts.all())
    with httpx.Client(base_url=server, follow_redirects=True) as client:
        assert client.get("/login").status_code == 400
    assert status(server, identity_provider.sign()).status_code == 401
    assert len(accounts.all()) == before


def test_the_export_command_uses_the_language_of_the_account(tmp_path, monkeypatch):
    accounts = Accounts(tmp_path)
    first, last = sorted((accounts.open("ben"), accounts.open("the-owner")), key=lambda a: a.id)
    last.service.set_language("de")  # loaded last
    first.store.set_language("en")
    first.service.create({"first_name": "Anna", "phones": [{"value": "1", "label": "Mobile"}]}, "Test")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    main(["export", str(tmp_path / "one.zip"), "--account", first.id])
    with zipfile.ZipFile(tmp_path / "one.zip") as z:
        assert b'"Mobile"' in z.read("contacts.json")


@pytest.mark.parametrize("path", ["/mcp/", "/mcpx", "/davx", "/dav", "/.well-knownx"])
def test_only_the_addresses_for_programs_have_no_security_headers(me, path):
    response = me.get(path, follow_redirects=False)
    assert (
        response.headers.get("cache-control") == "no-store" and "content-security-policy" in response.headers
    )
    assert me.post(path, headers={"Origin": "https://evil.example.org"}).status_code == 403


def test_the_browser_forgets_the_places_of_somebody_else(browser, service, identity_provider):  # noqa: F811
    """Where people are in the network and who is open is remembered in the browser, for one person."""
    anna, ben = (service.create({"first_name": name}, "Test") for name in ("Anna", "Ben"))
    service.set_relationship(anna, "friend", ben, "Test")
    stored = "() => JSON.stringify([{...localStorage}, {...sessionStorage}])"
    browser.goto("/network")
    browser.locator("#stage.ready").wait_for()
    browser.goto(f"/contacts/{anna}")
    browser.evaluate("localStorage.setItem('menu-circles', 'folded')")
    browser.goto("/people")
    assert anna in browser.evaluate(stored)  # going on as the same person keeps it
    identity_provider.sub = "ben"
    browser.goto("/login")
    browser.wait_for_url("**/")
    assert anna not in browser.evaluate(stored) and "folded" in browser.evaluate(stored)


def test_devices_are_set_up_with_the_own_user_name(server, ben, accounts):
    """The password decides about the account. The name is only there because every program asks for one."""
    page = ben.post("/settings", data={"name": "Phone", "kind": "dav"}).text
    card = page.split('class="key"')[1]
    address, name, password = (part.split("</code>")[0] for part in card.split("<code>")[1:4])
    assert (address, name) == (server + "/dav/", "ben.b")
    for user in (name, "me", "anything"):  # `me` is what the first devices were set up with
        response = httpx.request(
            "PROPFIND", address + "me/contacts/", auth=(user, password), headers={"Depth": "0"}
        )
        assert response.status_code == 207, user
    assert dav(server, "wrong").status_code == 401


def test_a_user_name_that_devices_cannot_send_is_not_offered(accounts):
    """In the sign-in of devices a colon separates name and password."""
    assert accounts.open("x", "X", "a:b").store.username == "me"
    assert accounts.open("y").store.username == "me"


def test_everyone_chooses_their_own_appearance(me, ben, accounts, store):
    ben.post("/settings/appearance", data={"theme": "dark"})
    assert accounts.known("ben").store.theme == "dark" and 'data-theme="dark"' in ben.get("/").text
    assert store.theme == "" and "data-theme" not in me.get("/").text


def test_signed_out_before_the_picture_is_computed_ahead_is_no_error(browser, service):  # noqa: F811
    """The request is then sent on to the identity provider, which the Content-Security-Policy blocks."""
    service.create({"first_name": "Anna"}, "Test")
    browser.goto("/people")
    browser.context.clear_cookies()
    browser.wait_for_timeout(2000)  # it starts a second after the page
