"""Web interface and sign-in in the browser, over real HTTP."""

import base64
import io
import re
import zipfile

import httpx
import pytest
from helpers import vcard

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


# --- Sign-in ---


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/new",
        "/contacts/a1",
        "/contacts/a1/edit",
        "/contacts/a1/photo",
        "/history",
        "/settings",
        "/about",
        "/export",
    ],
)
def test_nothing_is_visible_without_sign_in(guest, service, path):
    service.create({"first_name": "Secret Person"}, "Test")
    response = guest.get(path, follow_redirects=False)
    assert response.status_code == 303 and response.headers["Location"] == "/login"
    assert "Secret Person" not in response.text


@pytest.mark.parametrize(
    "path",
    [
        "/new",
        "/contacts/a1/edit",
        "/contacts/a1/delete",
        "/contacts/a1/photo",
        "/settings",
        "/history/1/restore",
    ],
)
def test_nothing_can_be_changed_without_sign_in(guest, store, path):
    assert guest.post(path, data={"name": "x", "kind": "api"}, follow_redirects=False).status_code == 303
    assert store.list_keys() == []


def test_forged_callback_is_rejected(guest):
    response = guest.get("/login/callback?code=x&state=y", follow_redirects=False)
    assert response.status_code == 400


def test_signing_out(me):
    me.post("/logout", follow_redirects=False)
    assert me.get("/", follow_redirects=False).status_code == 303


def test_forms_from_other_sites_are_rejected(me, store):
    for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"}):
        response = me.post("/settings", data={"name": "x", "kind": "api"}, headers=headers)
        assert response.status_code == 403
    assert store.list_keys() == []


def test_security_headers(me):
    headers = me.get("/").headers
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Cache-Control"] == "no-store"


# --- Pages ---


def test_list_and_search(me, service):
    service.create({"first_name": "Anna", "last_name": "Muster"}, "Test")
    service.create({"first_name": "Ben"}, "Test")
    assert "Anna Muster" in me.get("/").text and "Ben" in me.get("/").text
    found = me.get("/people", params={"search": "muster"}).text
    assert "Anna Muster" in found and ">Ben<" not in found


def test_contact_shows_data_and_escapes_html(me, service):
    uid = service.create(
        {
            "first_name": "<script>alert(1)</script>",
            "phones": [{"value": "+49 1", "label": "Mobile"}],
            "birthday": "--05-06",
        },
        "Test",
    )
    page = me.get(f"/contacts/{uid}").text
    assert "<script>alert" not in page and "&lt;script&gt;" in page
    assert "+49 1" in page and "Mobile" in page and "6 May" in page


def test_unknown_contact_gives_404(me):
    assert me.get("/contacts/missing").status_code == 404


def test_adding_and_removing_a_relationship(me, service):
    anna = service.create({"first_name": "Anna"}, "Test")
    ben = service.create({"first_name": "Ben"}, "Test")
    me.post(f"/contacts/{anna}/relationships", data={"person": ben, "kind": "child"})
    (b,) = service.contact(anna)["relationships"]
    assert (b["name"], b["label"]) == ("Ben", "Child")
    assert "Parent" in me.get(f"/contacts/{ben}").text
    me.post(f"/contacts/{anna}/relationships/{b['id']}/delete")
    assert service.contact(anna)["relationships"] == []


def test_relationship_forms_can_be_cancelled_without_javascript(me, service):
    anna = service.create({"first_name": "Anna"}, "Test")
    ben = service.create({"first_name": "Ben"}, "Test")
    service.set_relationship(ben, "child", anna, "Test")
    page = me.get(f"/contacts/{anna}").text
    cancel = f'<a class="secondary" href="/contacts/{anna}#relationships" data-cancel>Cancel</a>'
    changing = page.split('<ul class="surroundings', 1)[1].split("</ul>", 1)[0]
    adding = page.split('<details class="add-relationship">', 1)[1].split("</details>", 1)[0]
    assert cancel in changing and cancel in adding


def test_photo(me, pc):
    image = base64.b64encode(PNG).decode()
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", f"PHOTO;ENCODING=b;TYPE=PNG:{image}"), new=True)
    response = me.get("/contacts/a1/photo")
    assert response.content == PNG and response.headers["Content-Type"] == "image/png"
    assert "/contacts/a1/photo" in me.get("/contacts/a1").text


def test_photo_that_is_none_is_not_served(me, pc):
    evil = base64.b64encode(b"<html><script>alert(1)</script>").decode()
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", f"PHOTO;ENCODING=b;TYPE=PNG:{evil}"), new=True)
    assert me.get("/contacts/a1/photo").status_code == 404


def test_history_and_restoring(me, service):
    uid = service.create({"first_name": "Anna"}, "Test")
    service.delete(uid, "Phone")
    page = me.get("/history").text
    assert "Contact deleted" in page and "Phone" in page
    me.post(f"/history/{service.history()[0]['id']}/restore")
    assert service.contact(uid)["name"] == "Anna"


def test_creating_access_shows_the_password_once(me, server):
    page = me.post("/settings", data={"name": "Phone", "kind": "dav"}).text
    password = re.search(r"<code[^>]*>([a-z2-9]{5}(?:-[a-z2-9]{5}){3})</code>", page)[1]
    assert httpx.request("PROPFIND", server + "/dav/me/", auth=("me", password)).status_code == 207
    afterwards = me.get("/settings").text
    assert "Phone" in afterwards and password not in afterwards


def test_revoking_access(me, store):
    store.create_key("Phone", "dav")
    me.post(f"/settings/access/{store.list_keys()[0]['id']}/revoke")
    assert store.list_keys() == []


def test_export_in_the_browser_and_with_a_key(me, server, store, service):
    service.create({"first_name": "Anna"}, "Test")
    reader = {"Authorization": "Bearer " + store.create_key("Backup", "api-read")}
    for response in (me.get("/export"), httpx.get(server + "/export", headers=reader)):
        assert zipfile.ZipFile(io.BytesIO(response.content)).testzip() is None


# --- Sync with the real server ---


def test_devices_find_the_sync_from_the_base_address(server, store):
    password = store.create_key("Phone", "dav")
    for service in ("carddav", "caldav"):
        response = httpx.request("PROPFIND", f"{server}/.well-known/{service}", follow_redirects=False)
        assert response.status_code in (301, 307, 308)
        assert response.headers["Location"].endswith("/dav/")
    with httpx.Client(base_url=server, auth=("me", password)) as g:
        question = '<D:propfind xmlns:D="DAV:"><D:prop><D:current-user-principal/></D:prop></D:propfind>'
        response = g.request("PROPFIND", "/dav/", content=question, headers={"Depth": "0"})
        assert "/dav/me/" in response.text
        address = "/dav/me/contacts/a1.vcf"
        headers = {"Content-Type": "text/vcard", "If-None-Match": "*"}
        assert g.put(address, content=vcard("a1"), headers=headers).status_code == 201
        assert "Anna Muster" in g.get(address).text


def test_health(guest):
    assert guest.get("/healthz").json() == {"ok": True}


def test_files_of_the_page_are_checked_again_after_an_update(guest):
    """Otherwise a browser keeps the old icons or styles for a while after a new version."""
    first = guest.get("/static/icons.svg")
    assert first.headers["Cache-Control"] == "no-cache" and first.headers["ETag"]
    again = guest.get("/static/icons.svg", headers={"If-None-Match": first.headers["ETag"]})
    assert again.status_code == 304


def test_a_long_group_of_relationships_shows_five_and_a_button_for_the_rest(me, service):
    anna = service.create({"first_name": "Anna"}, "Test")
    for name in ("Ben", "Cleo", "David", "Emil", "Fritz", "Greta", "Hanna"):
        service.set_relationship(service.create({"first_name": name}, "Test"), "cousin", anna, "Test")
    page = me.get(f"/contacts/{anna}").text
    family = page.split('<ul class="surroundings', 1)[1].split("</ul>", 1)[0]
    assert family.count("<li") == 7  # without JavaScript all of them are there
    assert family.count('class="extra"') == 2
    assert 'aria-expanded="false"' in page and "2 more" in page


def test_a_group_of_six_is_shown_whole(me, service):
    anna = service.create({"first_name": "Anna"}, "Test")
    for name in ("Ben", "Cleo", "David", "Emil", "Fritz", "Greta"):
        service.set_relationship(service.create({"first_name": name}, "Test"), "cousin", anna, "Test")
    page = me.get(f"/contacts/{anna}").text
    assert 'class="extra"' not in page and "more-people" not in page
