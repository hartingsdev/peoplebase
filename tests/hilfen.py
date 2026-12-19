"""Ein CardDAV/CalDAV-Gerät für Tests. Es kennt nur das Protokoll, nicht die Innereien."""

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import httpx

NS = {"D": "DAV:", "CR": "urn:ietf:params:xml:ns:carddav", "C": "urn:ietf:params:xml:ns:caldav"}
BUCH = "/ich/kontakte/"
KALENDER = "/ich/geburtstage/"


def vcard(uid="a1", vorname="Anna", nachname="Muster", *zeilen):
    kopf = [
        "BEGIN:VCARD",
        "VERSION:3.0",
        f"UID:{uid}",
        f"FN:{vorname} {nachname}",
        f"N:{nachname};{vorname};;;",
    ]
    return "\r\n".join([*kopf, *zeilen, "END:VCARD", ""])


class Geraet:
    def __init__(self, app, passwort, name="ich"):
        self.http = httpx.Client(
            transport=httpx.WSGITransport(app=app), base_url="http://test", auth=(name, passwort)
        )

    def get(self, pfad):
        return self.http.get(pfad)

    def put(self, name, text, etag=None, neu=False, buch=BUCH):
        kopf = {"Content-Type": "text/vcard; charset=utf-8"}
        if etag:
            kopf["If-Match"] = etag
        if neu:
            kopf["If-None-Match"] = "*"
        return self.http.put(buch + name, content=text.encode(), headers=kopf)

    def delete(self, pfad, etag=None):
        return self.http.delete(pfad, headers={"If-Match": etag} if etag else {})

    def etag(self, name):
        return self.get(BUCH + name).headers["ETag"]

    def propfind(self, pfad, depth="0", felder="<D:resourcetype/>"):
        return self.http.request(
            "PROPFIND",
            pfad,
            headers={"Depth": depth},
            content=f'<D:propfind xmlns:D="DAV:" xmlns:C="{NS["C"]}" xmlns:CR="{NS["CR"]}">'
            f"<D:prop>{felder}</D:prop></D:propfind>",
        )

    def abgleich(self, pfad, marke=""):
        """Wie ein Gerät abgleicht: (neue Marke, geänderte Einträge, gelöschte Einträge)."""
        antwort = self.http.request(
            "REPORT",
            pfad,
            content=f'<D:sync-collection xmlns:D="DAV:"><D:sync-token>{marke}</D:sync-token>'
            "<D:sync-level>1</D:sync-level><D:prop><D:getetag/></D:prop></D:sync-collection>",
        )
        assert antwort.status_code == 207, antwort.text
        baum = ET.fromstring(antwort.content)
        geaendert, weg = set(), set()
        for eintrag in baum.findall("D:response", NS):
            status = eintrag.findtext("D:status", "", NS)
            (weg if "404" in status else geaendert).add(eintrag.findtext("D:href", "", NS))
        return baum.findtext("D:sync-token", "", NS), geaendert, weg

    def kontakte(self):
        _, namen, _ = self.abgleich(BUCH)
        return {n: self.get(n).text for n in namen}

    def termine(self):
        _, namen, _ = self.abgleich(KALENDER)
        return {n: self.get(n).text for n in namen}


def feld(text, name):
    """Wert der ersten Zeile eines Feldes in einer vCard oder einem Termin."""
    treffer = re.search(rf"^(?:item\d+\.)?{name}[^:\r\n]*:(.*?)\r?$", text, re.MULTILINE)
    return treffer and treffer[1]


class _Formular(HTMLParser):
    """Liest, was ein Browser aus dem Bearbeiten-Formular (id="kontaktformular") abschicken würde."""

    def __init__(self):
        super().__init__()
        self.werte, self.drin, self.vorlage, self.text, self.auswahl = {}, False, 0, None, None

    def _merken(self, name, wert):
        if self.drin and not self.vorlage and name:
            self.werte.setdefault(name, []).append(wert)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.drin = a.get("id") == "kontaktformular"
        elif tag == "template":
            self.vorlage += 1
        elif tag == "input" and (a.get("type") not in ("checkbox", "radio") or "checked" in a):
            if a.get("type") not in ("submit", "file"):
                self._merken(a.get("name"), a.get("value") or "")
        elif tag == "textarea":
            self.text = (a.get("name"), [])
        elif tag == "select":
            self.auswahl = [a.get("name"), None]
        elif tag == "option" and self.auswahl and ("selected" in a or self.auswahl[1] is None):
            self.auswahl[1] = a.get("value") or ""

    def handle_data(self, data):
        if self.text:
            self.text[1].append(data)

    def handle_endtag(self, tag):
        if tag == "form":
            self.drin = False
        elif tag == "template":
            self.vorlage -= 1
        elif tag == "textarea" and self.text:
            # Den ersten Zeilenumbruch nach <textarea> verschluckt der Browser.
            self._merken(self.text[0], "".join(self.text[1]).removeprefix("\n"))
            self.text = None
        elif tag == "select" and self.auswahl:
            self._merken(*self.auswahl)
            self.auswahl = None


def formular(seite: str) -> dict[str, list[str]]:
    leser = _Formular()
    leser.feed(seite)
    assert leser.werte, "Kein Formular gefunden"
    return leser.werte
