"""A CardDAV/CalDAV device for tests. It only knows the protocol, not the internals."""

import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from html.parser import HTMLParser

import httpx

from peoplebase.store import TIMEZONE

NS = {"D": "DAV:", "CR": "urn:ietf:params:xml:ns:carddav", "C": "urn:ietf:params:xml:ns:caldav"}
ADDRESS_BOOK = "/me/contacts/"
CALENDAR = "/me/birthdays/"


def app_today() -> date:
    """The day the app takes for today. `date.today()` is another one for some hours if the computer that
    runs the tests is set to a different zone."""
    return datetime.now(TIMEZONE).date()


def vcard(uid="a1", first_name="Anna", last_name="Muster", *lines):
    headers = [
        "BEGIN:VCARD",
        "VERSION:3.0",
        f"UID:{uid}",
        f"FN:{first_name} {last_name}",
        f"N:{last_name};{first_name};;;",
    ]
    return "\r\n".join([*headers, *lines, "END:VCARD", ""])


class Device:
    def __init__(self, app, password, name="me"):
        self.http = httpx.Client(
            transport=httpx.WSGITransport(app=app), base_url="http://test", auth=(name, password)
        )

    def get(self, path):
        return self.http.get(path)

    def put(self, name, text, etag=None, new=False, book=ADDRESS_BOOK):
        headers = {"Content-Type": "text/vcard; charset=utf-8"}
        if etag:
            headers["If-Match"] = etag
        if new:
            headers["If-None-Match"] = "*"
        return self.http.put(book + name, content=text.encode(), headers=headers)

    def delete(self, path, etag=None):
        return self.http.delete(path, headers={"If-Match": etag} if etag else {})

    def etag(self, name):
        return self.get(ADDRESS_BOOK + name).headers["ETag"]

    def propfind(self, path, depth="0", fields="<D:resourcetype/>"):
        return self.http.request(
            "PROPFIND",
            path,
            headers={"Depth": depth},
            content=f'<D:propfind xmlns:D="DAV:" xmlns:C="{NS["C"]}" xmlns:CR="{NS["CR"]}">'
            f"<D:prop>{fields}</D:prop></D:propfind>",
        )

    def sync(self, path, token=""):
        """Syncs like a device: (new token, changed items, deleted items)."""
        response = self.http.request(
            "REPORT",
            path,
            content=f'<D:sync-collection xmlns:D="DAV:"><D:sync-token>{token}</D:sync-token>'
            "<D:sync-level>1</D:sync-level><D:prop><D:getetag/></D:prop></D:sync-collection>",
        )
        assert response.status_code == 207, response.text
        tree = ET.fromstring(response.content)
        changed, gone = set(), set()
        for item in tree.findall("D:response", NS):
            status = item.findtext("D:status", "", NS)
            (gone if "404" in status else changed).add(item.findtext("D:href", "", NS))
        return tree.findtext("D:sync-token", "", NS), changed, gone

    def contacts(self):
        _, names, _ = self.sync(ADDRESS_BOOK)
        return {n: self.get(n).text for n in names}

    def events(self):
        _, names, _ = self.sync(CALENDAR)
        return {n: self.get(n).text for n in names}


def field(text, name):
    """Value of the first line of a field in a vCard or an event."""
    match = re.search(rf"^(?:item\d+\.)?{name}[^:\r\n]*:(.*?)\r?$", text, re.MULTILINE)
    return match and match[1]


class _Form(HTMLParser):
    """Reads what a browser would submit from the edit form (id="contact-form")."""

    def __init__(self):
        super().__init__()
        self.values, self.inside, self.template, self.text, self.select = {}, False, 0, None, None

    def _record(self, name, value):
        if self.inside and not self.template and name:
            self.values.setdefault(name, []).append(value)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.inside = a.get("id") == "contact-form"
        elif tag == "template":
            self.template += 1
        elif tag == "input" and (a.get("type") not in ("checkbox", "radio") or "checked" in a):
            if a.get("type") not in ("submit", "file"):
                self._record(a.get("name"), a.get("value") or "")
        elif tag == "textarea":
            self.text = (a.get("name"), [])
        elif tag == "select":
            self.select = [a.get("name"), None]
        elif tag == "option" and self.select and ("selected" in a or self.select[1] is None):
            self.select[1] = a.get("value") or ""

    def handle_data(self, data):
        if self.text:
            self.text[1].append(data)

    def handle_endtag(self, tag):
        if tag == "form":
            self.inside = False
        elif tag == "template":
            self.template -= 1
        elif tag == "textarea" and self.text:
            # The browser swallows the first line break after <textarea>.
            self._record(self.text[0], "".join(self.text[1]).removeprefix("\n"))
            self.text = None
        elif tag == "select" and self.select:
            self._record(*self.select)
            self.select = None


def read_form(page: str) -> dict[str, list[str]]:
    reader = _Form()
    reader.feed(page)
    assert reader.values, "No form found"
    return reader.values


def choose_person(within, name):
    """Picks somebody in the field of a new relationship, by typing."""
    field = within.get_by_role("combobox", name="Person")
    field.fill(name)
    field.press("Enter")
