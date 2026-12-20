"""Weboberfläche: ansehen und nachpflegen."""

import base64
import re
import zlib
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from itertools import groupby
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo

import httpx
from jinja2 import Environment, PackageLoader, StrictUndefined
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, MutableHeaders
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import forms as formular
from . import relationships as bez
from .auth import AnmeldungFehlgeschlagen, Oidc, Pruefer
from .dates import MONATE
from .dates import als_text as genau
from .dav import BENUTZER, Konflikt
from .entries import ARTEN as EINTRAGSARTEN
from .i18n import aktuell, gross, mehrzahl, namen, q, t
from .service import NichtGefunden, Verwaltung, suchform
from .store import WEBOBERFLAECHE, Store
from .vcard import BEZEICHNUNGEN, TYP_ZU_LABEL, Ungueltig, bildart

SITZUNGSDAUER = timedelta(days=30)
WER = WEBOBERFLAECHE
GROESSTES_FOTO = 20_000_000
ZEITZONE = ZoneInfo("Europe/Berlin")
# Nach Generationen, die älteste zuerst.
FAMILIE = (
    *("grosselternteil", "elternteil", "stiefelternteil", "onkel_tante", "pate"),
    *("verheiratet", "partner", "geschwister", "cousin"),
    *("kind", "stiefkind", "neffe_nichte", "patenkind", "enkelkind"),
)
GRUPPEN = (
    (q("Family"), FAMILIE),
    (q("Friendship"), ("bester_freund", "freund")),
    (q("Love"), ("date", "liebhaber", "verliebt_in", "geliebt_von", "ex")),
    (q("Work"), ("vorgesetzt", "mentor", "kollege", "unterstellt", "mentee")),
)
GESCHLECHTER = {"": q("not specified"), "w": q("female"), "m": q("male"), "d": q("non-binary")}
# Ganze Sätze für das Netz. Was hier fehlt, heißt „Ben ist der Sohn von Anna“.
SATZ = q("{a} is the {relationship} of {b}")
SAETZE = {
    "geschwister": q("{a} and {b} are siblings"),
    "verheiratet": q("{a} is married to {b}"),
    "partner": q("{a} and {b} are partners"),
    "freund": q("{a} and {b} are friends"),
    "bester_freund": q("{a} and {b} are close friends"),
    "date": q("{a} and {b} are dating"),
    "liebhaber": q("{a} and {b} are lovers"),
    "verliebt_in": q("{a} is in love with {b}"),
    "geliebt_von": q("{b} is in love with {a}"),
    "ex": q("{a} and {b} used to be a couple"),
    "kollege": q("{a} and {b} work together"),
    "vorgesetzt": q("{a} manages {b}"),
    "unterstellt": q("{a} reports to {b}"),
}
# Alle Texte, die network.js selbst einsetzt. Die übrigen stehen in netz.html.
NETZTEXTE = {
    "verbinden": q("Connect"),
    "waehlen": q("Who belongs to {name}?"),
    "nicht_verbunden": q("Not connected yet."),
    "direkt": q("Directly connected."),
    "ueber": q("Connected through {names}."),
    "kreis": q("Circle"),
    "familie": q("{name} family"),
    "und": q("{a} and {b}"),
    "nichts_gefunden": q("Nobody found"),
    "verbindungen": q("{name}, connections: {n}"),
    "keine_leitung": q("No connection to the server. Please try again."),
    "mehr": q("Show more"),
    "weniger": q("Show less"),
}
KOPF = {
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none';"
    " form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


class Schutz:
    """Schutzkopfzeilen für alle Antworten, und nur eigene Formulare dürfen etwas ändern."""

    def __init__(self, app, origin: str):
        self.app, self.origin = app, origin

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(("/dav", "/mcp", "/.well-known")):
            return await self.app(scope, receive, send)

        async def mit_kopf(nachricht):
            if nachricht["type"] == "http.response.start":
                kopf = MutableHeaders(scope=nachricht)
                for name, wert in KOPF.items():
                    kopf[name] = wert
                if not scope["path"].startswith("/statisch/"):
                    kopf["Cache-Control"] = "no-store"
            await send(nachricht)

        if scope["method"] not in ("GET", "HEAD") and Request(scope).headers.get("origin") != self.origin:
            antwort = PlainTextResponse(t("This request didn’t come from this site."), 403)
            return await antwort(scope, receive, mit_kopf)
        await self.app(scope, receive, mit_kopf)


def kennung(uid: str) -> str:
    """Eine UID darf alles enthalten, auch Schrägstriche. Für Adressen wird sie wenn nötig verpackt."""
    if re.fullmatch(r"[A-Za-z0-9_@-][A-Za-z0-9._@-]*", uid):
        return uid
    return "~" + base64.urlsafe_b64encode(uid.encode()).decode().rstrip("=")


def uid_aus(kennung: str) -> str:
    if not kennung.startswith("~"):
        return kennung
    return base64.urlsafe_b64decode(kennung[1:] + "=" * (-len(kennung[1:]) % 4)).decode()


def als_text(feld: str, wert) -> str:
    """Ein gespeicherter Wert in einer Zeile, für den Vergleich nach einer Änderung von woanders."""
    if feld == "geburtstag":
        wert = wert and genau(wert)
    elif feld in formular.DATEN:
        wert = genau(wert)
    elif feld == "geschlecht":
        wert = t(GESCHLECHTER[wert]) if wert else ""
    elif isinstance(wert, bool):
        wert = t("yes") if wert else t("no")
    elif isinstance(wert, list):
        wert = "; ".join(e if isinstance(e, str) else ", ".join(w for w in e.values() if w) for e in wert)
    return wert or t("empty")


def zeitpunkt(wert: str | None) -> str:
    if not wert:
        return t("never")
    lokal = datetime.fromisoformat(wert).astimezone(ZEITZONE)
    return f"{genau(lokal.date().isoformat())}, {lokal:%H:%M}"


def in_tagen(tage: int) -> str:
    return {0: t("today"), 1: t("tomorrow")}.get(tage) or t("in {n} days", n=tage)


def alter(geburtstag: str) -> int | None:
    if not geburtstag or geburtstag.startswith("--"):
        return None
    heute = datetime.now(UTC).astimezone(ZEITZONE).date()
    geboren = tuple(map(int, geburtstag.split("-")))
    return heute.year - geboren[0] - ((heute.month, heute.day) < geboren[1:])


def anfang(name: str) -> str:
    """Der Buchstabe, unter dem ein Name im Register steht. Umlaute stehen beim Grundbuchstaben."""
    erster = suchform(name)[:1].upper()
    return erster if erster.isalpha() else "#"


def initialen(k: dict) -> str:
    teile = [k["vorname"], k["nachname"]] if k["vorname"] or k["nachname"] else [k["name"]]
    return "".join(next((z for z in teil if z.isalnum()), "") for teil in teile).upper()


def rufnamen(personen: list[dict]) -> dict[str, str]:
    """Kurze Namen für das Netz. Heißen zwei gleich, hilft der Anfang des Nachnamens."""
    zahl = Counter(p["vorname"] for p in personen)
    return {
        p["uid"]: (p["vorname"] or p["name"])
        + (f" {p['nachname'][0]}." if p["vorname"] and p["nachname"] and zahl[p["vorname"]] > 1 else "")
        + (" †" if p["verstorben"] else "")
        for p in personen
    }


def register(kontakte: list[dict]) -> list[tuple[str, list[dict]]]:
    return [(b, list(gruppe)) for b, gruppe in groupby(kontakte, lambda k: anfang(k["name"]))]


def nach_tagen(verlauf: list[dict]) -> list[tuple[str, list[dict]]]:
    """Der Verlauf, unterteilt in Heute, Gestern und ältere Tage."""
    heute = datetime.now(UTC).astimezone(ZEITZONE).date()

    def tag(eintrag):
        return datetime.fromisoformat(eintrag["zeit"]).astimezone(ZEITZONE).date()

    nah = {heute: t("Today"), heute - timedelta(days=1): t("Yesterday")}
    return [(nah.get(wann) or genau(wann.isoformat()), list(g)) for wann, g in groupby(verlauf, tag)]


def rechner(adresse: str) -> str:
    """`https://fotos.example.org/p/1` wird zu `fotos.example.org`."""
    return urlsplit(adresse).hostname or adresse


def farbe(k: dict) -> str:
    """Jede Person behält ihre Farbe, auf jeder Seite und nach jedem Neustart."""
    return f"f{zlib.crc32(k['uid'].encode()) % 12}"


def seit(wert: str | None) -> str:
    if not wert:
        return t("Here for a while")
    heute = datetime.now(UTC).astimezone(ZEITZONE).date()
    tag = datetime.fromisoformat(wert).astimezone(ZEITZONE).date()
    tage = (heute - tag).days
    return {0: t("Today"), 1: t("Yesterday")}.get(tage) or (
        t("{n} days ago", n=tage) if tage < 14 else genau(tag.isoformat())
    )


def unterzeile(k: dict) -> str:
    """Woran man jemanden in einer Liste wiedererkennt."""
    orte = [a["ort"] for a in k["adressen"] if a["ort"]]
    return (
        k["kennengelernt"].split("\n")[0]
        or ", ".join(w for w in (k["beruf"], k["firma"]) if w)
        or (orte or [""])[0]
    )


def uhrzeit(wert: str) -> str:
    return f"{datetime.fromisoformat(wert).astimezone(ZEITZONE):%H:%M}"


def umfeld(beziehungen: list[dict], kontakte: dict[str, dict]) -> list[tuple[str, list[dict]]]:
    """Ordnet Beziehungen in Gruppen. Die Familie beginnt mit der ältesten Generation."""
    personen = [{**kontakte[b["uid"]], **b} for b in beziehungen if b["uid"] in kontakte]
    return [
        (t(name), gruppe)
        for name, arten in GRUPPEN
        if (gruppe := [p for art in arten for p in personen if p["art"] == art])
    ]


def artengruppen() -> list[tuple[str, list[tuple[str, str]]]]:
    """Alle Arten von Beziehungen für die Auswahl, gruppiert wie in der Anzeige."""
    return [(t(name), [(art, bez.bezeichnung(art)) for art in arten]) for name, arten in GRUPPEN]


def routen(
    verwaltung: Verwaltung, store: Store, oidc: Oidc, pruefer: Pruefer, nutzer: str, origin: str
) -> list:
    vorlagen = Environment(
        loader=PackageLoader("peoplebase", "templates"), autoescape=True, undefined=StrictUndefined
    )
    vorlagen.filters |= {
        "kennung": kennung,
        "zeitpunkt": zeitpunkt,
        "in_tagen": in_tagen,
        "alter": alter,
        "initialen": initialen,
        "uhrzeit": uhrzeit,
        "farbe": farbe,
        "genau": genau,
        "rechner": rechner,
        "seit": seit,
        "unterzeile": unterzeile,
        "gross": gross,
    }
    vorlagen.globals |= {"t": t, "mehrzahl": mehrzahl, "sprache": aktuell}

    def seite(name: str, status: int = 200, **werte) -> HTMLResponse:
        return HTMLResponse(vorlagen.get_template(name).render(**werte), status)

    def ansicht(name: str, bereich: str, status: int = 200, **werte) -> HTMLResponse:
        """Eine Seite mit Navigation und den Zahlen, die darin stehen."""
        leiste = {
            "alle": len(verwaltung.liste()),
            "offen": len(verwaltung.zu_ergaenzen()),
            "geburtstage": len(verwaltung.geburtstage(30)),
            "kreise": verwaltung.kreise(),
        }
        return seite(name, status, bereich=bereich, leiste=leiste, **werte)

    def meldung(text: str, status: int, **werte) -> HTMLResponse:
        return seite("message.html", status, text=text, **werte)

    def zurueck(pfad: str) -> RedirectResponse:
        return RedirectResponse(pfad, 303)

    def melden(request, text: str, rueckgaengig: bool = False) -> None:
        """Was gerade geklappt hat. Erscheint einmal auf der nächsten Seite."""
        request.session["erfolg"] = {"text": text, "rueckgaengig": rueckgaengig}

    def hinweis(request) -> dict | None:
        return request.session.pop("erfolg", None)

    def angemeldet(request) -> bool:
        return bool(nutzer) and store.sitzung(request.session.get("sitzung", "")) == nutzer

    def geschuetzt(funktion):
        """Anmeldung verlangen, Formular einlesen, Fachfehler als Seite zeigen."""

        async def endpunkt(request):
            if not angemeldet(request):
                return zurueck("/anmelden")
            f = FormData()
            if request.method == "POST":
                if int(request.headers.get("content-length", 0)) > GROESSTES_FOTO:
                    return meldung(t("That file is too big, the limit is 20 MB."), 413)
                werte = (await request.form()).multi_items()
                f = FormData([(k, w if isinstance(w, str) else await w.read()) for k, w in werte])
            try:
                return await run_in_threadpool(funktion, request, f)
            except (NichtGefunden, Konflikt, Ungueltig, KeyError, ValueError) as fehler:
                status = {NichtGefunden: 404, Konflikt: 409}.get(type(fehler), 400)
                if request.headers.get("x-teil"):
                    return PlainTextResponse(str(fehler), status)
                return meldung(str(fehler), status)

        return endpunkt

    # --- Anmeldung ---

    def anmelden(request):
        try:
            ziel, merken = oidc.beginnen()
        except (httpx.HTTPError, AnmeldungFehlgeschlagen):
            return meldung(t("The sign-in service can’t be reached right now."), 502)
        request.session.clear()
        request.session["anmeldung"] = merken
        return RedirectResponse(ziel, 303)

    def rueckkehr(request):
        merken = request.session.pop("anmeldung", None)
        if not merken or request.query_params.get("state") != merken["state"]:
            return meldung(t("This sign-in has expired. Please start again."), 400, anmelden=True)
        try:
            sub = oidc.abschliessen(request.query_params.get("code", ""), merken)
        except (httpx.HTTPError, AnmeldungFehlgeschlagen):
            return meldung(t("Signing in didn’t work. Please try again."), 400, anmelden=True)
        if not nutzer or sub != nutzer:
            return meldung(
                t(
                    "This account has no access here. Its ID is {id}."
                    " To give it access, set OIDC_NUTZER to this ID.",
                    id=sub,
                ),
                403,
                anmelden=True,
            )
        request.session.clear()
        request.session["sitzung"] = store.sitzung_beginnen(sub, SITZUNGSDAUER)
        return zurueck("/")

    def abmelden(request):
        store.sitzung_beenden(request.session.get("sitzung", ""))
        request.session.clear()
        return meldung(t("You’re signed out."), 200, anmelden=True)

    # --- Kontakte ---

    def auswahl(request) -> dict:
        """Wer in der Liste steht: nach Suche, Kreis oder einer der festen Ansichten."""
        q = request.query_params
        suche, kreis, art = q.get("suche", "").strip(), q.get("kreis", ""), q.get("ansicht", "")
        if art == "ergaenzen":
            titel, kontakte = t("To complete"), verwaltung.zu_ergaenzen()
        elif art == "geburtstage":
            titel, kontakte = t("Birthdays"), mit_kontakt(verwaltung.geburtstage(366))
        else:
            art, titel, kontakte = "", kreis or t("Everyone"), verwaltung.liste(suche)
        if kreis:
            kontakte = [k for k in kontakte if kreis in k["kreise"]]
        if suche and art:
            gefunden = {k["uid"] for k in verwaltung.liste(suche)}
            kontakte = [k for k in kontakte if k["uid"] in gefunden]
        gruppen = [("", kontakte)] if art else register(kontakte)
        anhang = urlencode([(n, w) for n, w in (("ansicht", art), ("kreis", kreis), ("suche", suche)) if w])
        return {
            "suche": suche,
            "kreis": kreis,
            "art": art,
            "titel": titel,
            "gruppen": gruppen,
            "anzahl": len(kontakte),
            "anhang": f"?{anhang}" if anhang else "",
        }

    def mit_kontakt(geburtstage: list[dict]) -> list[dict]:
        alle = {k["uid"]: k for k in verwaltung.liste()}
        return [{**alle[g["uid"]], **g} for g in geburtstage]

    def start(request, _):
        kreis = request.query_params.get("kreis", "")
        offen = verwaltung.zu_ergaenzen()
        return ansicht(
            "today.html",
            "heute",
            offen=offen[:2],
            mehr_offen=len(offen) > 2,
            vorschlaege=verwaltung.herkunft(4),
            geburtstage=mit_kontakt(verwaltung.geburtstage(60))[:5],
            kontakte=[k for k in verwaltung.liste() if not kreis or kreis in k["kreise"]],
            kreis=kreis,
            hinweis=hinweis(request),
        )

    def menschen(request, _):
        return ansicht("people.html", "menschen", k=None, w=auswahl(request), hinweis=hinweis(request))

    def personendaten(uid: str) -> dict:
        k = verwaltung.kontakt(uid)
        andere = [a for a in verwaltung.liste() if a["uid"] != uid]
        return {
            "k": k,
            "andere": andere,
            "umfeld": umfeld(k["beziehungen"], {a["uid"]: a for a in andere}),
            "artengruppen": artengruppen(),
            "eintragsarten": EINTRAGSARTEN,
            "verlauf": verwaltung.verlauf(uid, 10),
        }

    def kontakt(request, _):
        werte = personendaten(uid_aus(request.path_params["uid"]))
        if request.headers.get("x-teil") == "person":
            return seite("person.html", hinweis=None, **werte)
        return ansicht("people.html", "menschen", w=auswahl(request), hinweis=hinweis(request), **werte)

    def feld(request, f):
        """Ein Wert, der direkt auf der Seite geändert wurde. Antwortet mit der neuen Personenansicht."""
        uid = uid_aus(request.path_params["uid"])
        neu = formular.einzeln(verwaltung.kontakt(uid), f.get("feld", ""), f.get("nr", ""), f.get("wert", ""))
        try:
            verwaltung.aendern(uid, neu, f["stand"], WER)
        except (Ungueltig, Konflikt) as fehler:
            return PlainTextResponse(str(fehler), 409 if isinstance(fehler, Konflikt) else 400)
        return seite("person.html", hinweis=None, **personendaten(uid))

    def eintrag(request, f):
        uid = uid_aus(request.path_params["uid"])
        art, angaben, nummer = formular.eintrag(f)
        verwaltung.eintrag_setzen(uid, art, angaben, WER, nummer, f.get("stand"))
        return zurueck(f"/kontakt/{kennung(uid)}")

    def eintrag_weg(request, _):
        uid = uid_aus(request.path_params["uid"])
        verwaltung.eintrag_entfernen(uid, request.path_params["nummer"], WER)
        return zurueck(f"/kontakt/{kennung(uid)}")

    def ergaenzen(request, f):
        uid = uid_aus(request.path_params["uid"])
        name = verwaltung.kontakt(uid)["name"]
        woher = next((w for w in map(str.strip, f.getlist("kennengelernt")) if w), "")
        if f.get("ueberspringen") == "ja":
            verwaltung.aendern(uid, {"uebersprungen": True}, f["stand"], WER)
            melden(request, t("You won’t be asked about {name} again.", name=name))
        elif woher:
            verwaltung.aendern(uid, {"kennengelernt": woher}, f["stand"], WER)
            melden(request, t("Saved: {name}, {text}.", name=name, text=woher))
        return zurueck("/")

    def netz(request, _):
        daten = verwaltung.netz()
        personen = daten["personen"] + daten["allein"]
        platz = {p["uid"]: n for n, p in enumerate(personen)}
        bekannt = uid_aus(request.query_params.get("person", ""))
        gewaehlt = bekannt if bekannt in platz else None
        kurz = rufnamen(personen)
        knoten = [
            {
                "name": p["name"],
                "kurz": kurz[p["uid"]],
                "nachname": p["nachname"],
                "initialen": initialen(p),
                "farbe": farbe(p),
                "geschlecht": p["geschlecht"],
                "kreise": p["kreise"],
                "foto": p["foto"],
                "pfad": f"/kontakt/{kennung(p['uid'])}",
                "kennung": kennung(p["uid"]),
                "uid": p["uid"],
            }
            for p in personen
        ]
        umgebung = {p["uid"]: [] for p in daten["personen"]}
        for k in daten["kanten"]:
            umgebung[k["a"]].append((k["b_ist"], personen[platz[k["b"]]]))
            umgebung[k["b"]].append((k["a_ist"], personen[platz[k["a"]]]))
        gruppen = [(t(titel), arten) for titel, arten in GRUPPEN]
        vorhanden = {k["art"] for k in daten["kanten"]}
        return ansicht(
            "network.html",
            "netz",
            netz={
                "knoten": knoten,
                "kanten": [{**k, "a": platz[k["a"]], "b": platz[k["b"]]} for k in daten["kanten"]],
                "gewaehlt": platz.get(gewaehlt),
                "arten": {
                    art: {
                        "gegen": bez.gegenrichtung(art),
                        "satz": t(SAETZE.get(art, SATZ)),
                        "namen": {g: bez.wort(art, g) for g in ("", "m", "w")},
                    }
                    for art in bez.ARTEN
                },
                "gruppen": [{"titel": titel, "arten": arten} for titel, arten in gruppen],
                "texte": {name: t(text) for name, text in NETZTEXTE.items()},
            },
            filter=[(n, titel) for n, (titel, arten) in enumerate(gruppen) if vorhanden & set(arten)],
            liste=[(p, umgebung[p["uid"]]) for p in daten["personen"]],
            allein=daten["allein"],
            hinweis=None,
            **(personendaten(gewaehlt) if gewaehlt else {"k": None}),
        )

    def formularseite(k: dict | None, eingabe: dict, status: int = 200, fehler: str = "", anders=()):
        gewaehlt = eingabe["kreise"]
        kreise = [name for name, _ in verwaltung.kreise()]
        return ansicht(
            "edit.html",
            "menschen",
            status,
            kreise=kreise + [k for k in gewaehlt if k not in kreise],
            k=k,
            e=eingabe,
            fehler=fehler,
            anders=anders,
            monate=list(enumerate(map(t, MONATE), 1)),
            geschlechter=[(wert, t(name)) for wert, name in GESCHLECHTER.items()],
            labels=[t(TYP_ZU_LABEL[typ]) for typ in ("cell", "home", "work", "fax")],
            dienste=[t("Website"), "Signal", "Telegram", "Threema", "WhatsApp", "Matrix", "Instagram"],
            personen=[p for p in verwaltung.liste() if not k or p["uid"] != k["uid"]],
        )

    def neu(request, f):
        if request.method == "GET":
            return formularseite(None, formular.LEER)
        eingabe = formular.aus_formular(f)
        try:
            uid = verwaltung.anlegen(formular.felder(eingabe), WER)
        except Ungueltig as fehler:
            return formularseite(None, eingabe, 400, str(fehler))
        melden(request, t("Contact added."))
        return zurueck(f"/kontakt/{kennung(uid)}")

    def bearbeiten(request, f):
        uid = uid_aus(request.path_params["uid"])
        k = verwaltung.kontakt(uid)
        if request.method == "GET":
            return formularseite(k, formular.aus_kontakt(k))
        eingabe = formular.aus_formular(f)
        try:
            felder = formular.felder(eingabe)
            verwaltung.aendern(uid, felder, f["stand"], WER)
        except Ungueltig as fehler:
            # Der alte Stand bleibt im Formular, sonst fiele eine Änderung von woanders nicht mehr auf.
            return formularseite({**k, "stand": f["stand"]}, eingabe, 400, str(fehler))
        except Konflikt:
            k = verwaltung.kontakt(uid)
            anders = [
                (t(BEZEICHNUNGEN[x]), als_text(x, k["ueber_name"] if x == "kennengelernt_ueber" else k[x]))
                for x in felder
                if k[x] != felder[x]
            ]
            return formularseite(k, eingabe, 409, anders=anders)
        melden(request, t("Saved."))
        return zurueck(f"/kontakt/{kennung(uid)}")

    def loeschen(request, _):
        uid = uid_aus(request.path_params["uid"])
        name = verwaltung.kontakt(uid)["name"]
        verwaltung.loeschen(uid, WER)
        melden(request, t("{name} has been deleted.", name=name), rueckgaengig=True)
        return zurueck("/menschen")

    def foto_setzen(request, f):
        uid = uid_aus(request.path_params["uid"])
        if f.get("entfernen") == "ja":
            verwaltung.foto_setzen(uid, None, WER)
            melden(request, t("Photo removed."))
        else:
            bild = f.get("foto")
            verwaltung.foto_setzen(uid, bild if isinstance(bild, bytes) else b"", WER)
            melden(request, t("Photo saved."))
        return zurueck(f"/kontakt/{kennung(uid)}")

    def beziehung_neu(request, f):
        uid = uid_aus(request.path_params["uid"])
        verwaltung.beziehung_setzen(f["person"], f["art"], uid, WER)
        return zurueck(f"/kontakt/{kennung(uid)}#beziehungen")

    def beziehung_weg(request, _):
        verwaltung.beziehung_entfernen(request.path_params["nummer"], WER)
        return zurueck(f"/kontakt/{request.path_params['uid']}#beziehungen")

    def foto(request, _):
        bild = verwaltung.foto(uid_aus(request.path_params["uid"])) or b""
        art = bildart(bild)
        return Response(bild, media_type=art) if art else PlainTextResponse(t("No photo"), 404)

    # --- Verlauf, Zugänge, Export ---

    def verlauf(request, _):
        return ansicht(
            "history.html",
            "verlauf",
            tage=nach_tagen(verwaltung.verlauf()),
            vorhanden={k["uid"] for k in verwaltung.liste()},
            hinweis=hinweis(request),
        )

    def wiederherstellen(request, _):
        verwaltung.wiederherstellen(request.path_params["nummer"], WER)
        melden(request, t("Change undone."))
        return zurueck("/verlauf")

    def zugangsseite(request, neu: dict | None = None):
        return ansicht(
            "devices.html",
            "zugaenge",
            zugaenge=store.schluessel(),
            neu=neu,
            origin=origin,
            benutzer=BENUTZER,
            sprachen=namen(),
            hinweis=hinweis(request),
        )

    def zugaenge(request, f):
        if request.method == "GET":
            return zugangsseite(request)
        name = " ".join(f.get("name", "").split())[:60]
        if not name or f.get("art") not in ("dav", "api", "api-lesen"):
            raise Ungueltig(t("Please enter a name."))
        return zugangsseite(
            request, {"name": name, "art": f["art"], "klartext": store.schluessel_anlegen(name, f["art"])}
        )

    def widerrufen(request, _):
        store.schluessel_widerrufen(request.path_params["nummer"])
        melden(request, t("Access revoked."))
        return zurueck("/zugaenge")

    def sprache_setzen(request, f):
        verwaltung.sprache_setzen(f.get("sprache", ""))
        melden(request, t("The language is now English."))
        return zurueck("/zugaenge")

    def export(request):
        art, _, token = request.headers.get("Authorization", "").partition(" ")
        erlaubt = angemeldet(request) or (art.lower() == "bearer" and pruefer.pruefen(token))
        if not erlaubt:
            return zurueck("/anmelden")
        name = f"peoplebase-{date.today():%Y-%m-%d}.zip"
        return Response(
            verwaltung.export(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    uid = "/kontakt/{uid}"
    return [
        Mount("/statisch", StaticFiles(directory=Path(__file__).parent / "static")),
        Route("/anmelden", anmelden),
        Route("/anmelden/zurueck", rueckkehr),
        Route("/abmelden", abmelden, methods=["POST"]),
        Route("/", geschuetzt(start)),
        Route("/neu", geschuetzt(neu), methods=["GET", "POST"]),
        Route("/menschen", geschuetzt(menschen)),
        Route("/netz", geschuetzt(netz)),
        Route(uid, geschuetzt(kontakt)),
        Route(uid + "/feld", geschuetzt(feld), methods=["POST"]),
        Route(uid + "/eintrag", geschuetzt(eintrag), methods=["POST"]),
        Route(uid + "/eintrag/{nummer:int}/entfernen", geschuetzt(eintrag_weg), methods=["POST"]),
        Route(uid + "/ergaenzen", geschuetzt(ergaenzen), methods=["POST"]),
        Route(uid + "/bearbeiten", geschuetzt(bearbeiten), methods=["GET", "POST"]),
        Route(uid + "/loeschen", geschuetzt(loeschen), methods=["POST"]),
        Route(uid + "/foto", geschuetzt(foto)),
        Route(uid + "/foto", geschuetzt(foto_setzen), methods=["POST"]),
        Route(uid + "/beziehung", geschuetzt(beziehung_neu), methods=["POST"]),
        Route(uid + "/beziehung/{nummer:int}/entfernen", geschuetzt(beziehung_weg), methods=["POST"]),
        Route("/verlauf", geschuetzt(verlauf)),
        Route("/verlauf/{nummer:int}/wiederherstellen", geschuetzt(wiederherstellen), methods=["POST"]),
        Route("/zugaenge", geschuetzt(zugaenge), methods=["GET", "POST"]),
        Route("/zugaenge/{nummer:int}/widerrufen", geschuetzt(widerrufen), methods=["POST"]),
        Route("/sprache", geschuetzt(sprache_setzen), methods=["POST"]),
        Route("/export", export),
    ]
