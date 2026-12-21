"""What an AI can see and do through the MCP endpoint, over real HTTP."""

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

import httpx
import httpx2
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


def run_async(coroutine):
    """asyncio.run() in a thread of its own: the shared browser keeps an event loop running in this one."""
    with ThreadPoolExecutor(1) as thread:
        return thread.submit(asyncio.run, coroutine).result()


@asynccontextmanager
async def connected(server, token):
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=10) as http,
        Client(streamable_http_client(server + "/mcp", http_client=http)) as client,
    ):
        yield client


def call_tools(server, token, *calls):
    """Makes calls one after the other. A call may be built from the results so far."""

    async def run():
        async with connected(server, token) as client:
            results = []
            for call in calls:
                name, details = call(results) if callable(call) else call
                r = await client.call_tool(name, details)
                text = "".join(c.text for c in r.content)
                data = r.structured_content or {}
                results.append(f"ERROR {text}" if r.is_error else data.get("result", data))
            return results

    return run_async(run())


def status(server, token):
    headers = {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    question = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    return httpx.post(server + "/mcp", json=question, headers=headers)


@pytest.fixture
def key(store):
    return store.create_key("Assistant", "api")


def test_creating_connecting_and_looking_up(server, key, pc):
    e = call_tools(
        server,
        key,
        ("create_contact", {"fields": {"first_name": "Anna", "last_name": "Muster", "birthday": "--05-06"}}),
        ("create_contact", {"fields": {"first_name": "Ben", "phones": [{"value": "1", "label": "Mobile"}]}}),
        lambda e: ("set_relationship", {"person": e[1]["uid"], "kind": "child", "of": e[0]["uid"]}),
        ("search_contacts", {"search": "muster"}),
        lambda e: ("get_contact", {"uid": e[3][0]["uid"]}),
    )
    assert [k["name"] for k in e[3]] == ["Anna Muster"]
    assert [(b["name"], b["label"]) for b in e[4]["relationships"]] == [("Ben", "Child")]
    assert len(pc.contacts()) == 2 and len(pc.events()) == 1


def test_the_server_tells_its_version(server, key):
    async def run():
        async with connected(server, key) as client:
            return client.server_info

    info = run_async(run())
    assert (info.name, info.version) == ("Peoplebase", "1.2.3")


def test_updating_needs_the_current_version(server, key, service):
    uid = service.create({"first_name": "Anna"}, "Test")
    version = service.contact(uid)["version"]
    good, old = call_tools(
        server,
        key,
        ("update_contact", {"uid": uid, "version": version, "fields": {"how_met": "Choir"}}),
        ("update_contact", {"uid": uid, "version": version, "fields": {"how_met": "Sports"}}),
    )
    assert good["how_met"] == "Choir"
    assert old.startswith("ERROR") and "changed in the meantime" in old
    assert service.history(uid)[0]["actor"] == "Assistant"


def test_deleting_needs_the_right_name_and_can_be_undone(server, key, service):
    uid = service.create({"first_name": "Anna", "last_name": "Muster"}, "Test")
    (wrong,) = call_tools(server, key, ("delete_contact", {"uid": uid, "confirm_name": "Ben"}))
    assert wrong.startswith("ERROR") and len(service.contacts()) == 1
    call_tools(server, key, ("delete_contact", {"uid": uid, "confirm_name": "Anna Muster"}))
    assert service.contacts() == []
    call_tools(
        server,
        key,
        ("get_history", {"uid": uid}),
        lambda e: ("restore", {"history_id": e[0][0]["id"]}),
    )
    assert len(service.contacts()) == 1


def test_creating_changing_and_removing_entries(server, key, service):
    uid = service.create({"first_name": "Anna"}, "Test")

    def entry(e, index=0):
        return e[index]["entries"]["gift"][0]

    e = call_tools(
        server,
        key,
        ("set_entry", {"uid": uid, "kind": "gift", "details": {"title": "Book", "value": "20 €"}}),
        lambda e: (
            "set_entry",
            {
                "uid": uid,
                "kind": "gift",
                "details": {"title": "Book", "done": True},
                "entry_id": entry(e)["id"],
                "version": entry(e)["version"],
            },
        ),
        lambda e: ("remove_entry", {"uid": uid, "entry_id": entry(e)["id"]}),
        ("get_contact", {"uid": uid}),
    )
    assert entry(e, 1)["done"] is True and e[3]["entries"]["gift"] == []


def test_understandable_errors(server, key):
    a, b = call_tools(
        server,
        key,
        ("get_contact", {"uid": "missing"}),
        ("create_contact", {"fields": {"first_name": "A", "birthday": "6 May"}}),
    )
    assert "doesn’t exist" in a and "YYYY-MM-DD" in b


def test_read_only_key_may_only_read(server, store, service):
    uid = service.create({"first_name": "Anna"}, "Test")
    version = service.contact(uid)["version"]
    read_only = store.create_key("Reader", "api-read")
    e = call_tools(
        server,
        read_only,
        ("search_contacts", {}),
        ("upcoming_birthdays", {}),
        ("get_history", {}),
        ("create_contact", {"fields": {"first_name": "Ben"}}),
        ("update_contact", {"uid": uid, "version": version, "fields": {"note": "x"}}),
        ("delete_contact", {"uid": uid, "confirm_name": "Anna"}),
        ("set_relationship", {"person": uid, "kind": "friend", "of": uid}),
        ("remove_relationship", {"relationship_id": 1}),
        ("set_entry", {"uid": uid, "kind": "note", "details": {"text": "x"}}),
        ("remove_entry", {"uid": uid, "entry_id": 1}),
        ("restore", {"history_id": 1}),
    )
    assert [k["name"] for k in e[0]] == ["Anna"]
    assert all(str(x).startswith("ERROR") and "read-only" in x for x in e[3:])
    assert [k["name"] for k in service.contacts()] == ["Anna"]


def test_tools_are_marked_as_reading_or_changing(server, key):
    async def run():
        async with connected(server, key) as client:
            return {t.name: t.annotations.read_only_hint for t in (await client.list_tools()).tools}

    tools = run_async(run())
    assert not any("erase" in name for name in tools)  # Only a person deletes for good.
    read_only = {name for name, read_only in tools.items() if read_only}
    assert read_only == {
        "search_contacts",
        "get_contact",
        "upcoming_birthdays",
        "open_promises",
        "get_history",
        "contacts_to_complete",
        "overview",
        "find_duplicates",
        "get_device_rules",
    }


# --- Sign-in ---


def test_nothing_works_without_sign_in_and_the_way_to_oauth_is_given(server, identity_provider):
    response = status(server, None)
    assert response.status_code == 401
    assert "resource_metadata" in response.headers["WWW-Authenticate"]
    details = httpx.get(server + "/.well-known/oauth-protected-resource/mcp").json()
    assert details["resource"] == server + "/mcp"
    assert details["authorization_servers"] == [identity_provider.issuer]


def test_oauth_token_of_the_owner_may_do_everything(server, identity_provider, service):
    call_tools(server, identity_provider.sign(), ("create_contact", {"fields": {"first_name": "Anna"}}))
    assert service.history()[0]["actor"] == "AI (OAuth)"


@pytest.mark.parametrize(
    "error",
    [
        {"sub": "someone-else"},
        {"aud": "other-app"},
        {"iss": "https://evil.example/"},
        {"exp": int(time.time()) - 120},
        {"at_hash": "x"},  # an ID token is not an access token
        {"nonce": "x"},
        {"key": rsa.generate_private_key(public_exponent=65537, key_size=2048)},
    ],
    ids=lambda f: next(iter(f)),
)
def test_wrong_oauth_tokens_are_rejected(server, identity_provider, error):
    assert status(server, identity_provider.sign(**error)).status_code == 401


def test_app_password_and_revoked_key_are_not_valid(server, store, key):
    assert status(server, store.create_key("Phone", "dav")).status_code == 401
    store.revoke_key(next(k["id"] for k in store.list_keys() if k["name"] == "Assistant"))
    assert status(server, key).status_code == 401


def test_result_is_valid_json(server, key, service):
    service.create({"first_name": "Änne"}, "Test")
    (items,) = call_tools(server, key, ("search_contacts", {}))
    assert "Änne" in json.dumps(items, ensure_ascii=False)


def test_history_says_what_changed(server, key, service):
    uid = service.create({"first_name": "Greta", "phones": [{"value": "+49 241 5550108"}]}, "Test")
    service.update(uid, {"phones": [{"value": "+49 241 5550199"}]}, None, "Test")
    ((latest, *_),) = call_tools(server, key, ("get_history", {"uid": uid}))
    assert latest["changes"] == ["Phone: +49 241 5550108 → +49 241 5550199"]
