"""Weboberfläche: ansehen und nachpflegen."""

import base64
import re
from datetime import UTC, date, datetime, timedelta
from itertools import groupby
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from jinja2 import Environment, PackageLoader, StrictUndefined
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, MutableHeaders
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import beziehungen as bez
from . import formular
from .auth import AnmeldungFehlgeschlagen, Oidc, Pruefer
from .dav import BENUTZER, Konflikt
from .service import BEZEICHNUNGEN, NichtGefunden, Verwaltung, suchform
from .store import Store
from .vcard import Ungueltig, bildart

SITZUNGSDAUER = timedelta(days=30)
WER = "Weboberfläche"
GROESSTES_FOTO = 20_000_000
ZEITZONE = ZoneInfo("Europe/Berlin")
MONATE = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()
# Wo eine Person im Bild der Beziehungen steht: ältere Generationen oben, jüngere unten.
OBEN = (("grosselternteil",), ("elternteil", "stiefelternteil", "onkel_tante", "pate"))
NEBEN = ("verheiratet", "partner", "geschwister", "cousin")
UNTEN = (("kind", "stiefkind", "neffe_nichte", "patenkind"), ("enkelkind",))
KREISE = (
    ("Freundschaft", ("bester_freund", "freund")),
    ("Liebe", ("date", "liebhaber", "verliebt_in", "geliebt_von", "ex")),
    ("Arbeit", ("vorgesetzt", "mentor", "kollege", "unterstellt", "mentee")),
)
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
            antwort = PlainTextResponse("Diese Anfrage kam nicht von dieser Seite.", 403)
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


def datum(wert: str) -> str:
    """`1990-05-06` wird zu `6. Mai 1990`, `--05-06` zu `6. Mai`."""
    jahr = "" if wert.startswith("--") else " " + wert[:4]
    return f"{int(wert[-2:])}. {MONATE[int(wert[-5:-3]) - 1]}{jahr}"


def als_text(feld: str, wert) -> str:
    """Ein gespeicherter Wert in einer Zeile, für den Vergleich nach einer Änderung von woanders."""
    if feld == "geburtstag":
        wert = wert and datum(wert)
    elif feld == "geschlecht":
        wert = {"w": "weiblich", "m": "männlich", "d": "divers"}.get(wert, "")
    elif isinstance(wert, bool):
        wert = "ja" if wert else "nein"
    elif isinstance(wert, list):
        wert = "; ".join(", ".join(t for t in e.values() if t) for e in wert)
    return wert or "leer"


def zeitpunkt(wert: str | None) -> str:
    if not wert:
        return "noch nie"
    lokal = datetime.fromisoformat(wert).astimezone(ZEITZONE)
    return f"{lokal.day}. {MONATE[lokal.month - 1]} {lokal.year}, {lokal:%H:%M}"


def in_tagen(tage: int) -> str:
    return {0: "heute", 1: "morgen"}.get(tage, f"in {tage} Tagen")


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


def register(kontakte: list[dict]) -> list[tuple[str, list[dict]]]:
    return [(b, list(gruppe)) for b, gruppe in groupby(kontakte, lambda k: anfang(k["name"]))]


def nach_tagen(verlauf: list[dict]) -> list[tuple[str, list[dict]]]:
    """Der Verlauf, unterteilt in Heute, Gestern und ältere Tage."""
    heute = datetime.now(UTC).astimezone(ZEITZONE).date()

    def tag(eintrag):
        return datetime.fromisoformat(eintrag["zeit"]).astimezone(ZEITZONE).date()

    namen = {heute: "Heute", heute - timedelta(days=1): "Gestern"}
    return [(namen.get(t) or datum(t.isoformat()), list(g)) for t, g in groupby(verlauf, tag)]


def uhrzeit(wert: str) -> str:
    return f"{datetime.fromisoformat(wert).astimezone(ZEITZONE):%H:%M}"


def umfeld(beziehungen: list[dict], kontakte: dict[str, dict]) -> dict:
    """Ordnet Beziehungen für die Anzeige: Familie nach Generationen, alles andere in Gruppen."""
    personen = [{**kontakte[b["uid"]], **b} for b in beziehungen if b["uid"] in kontakte]

    def mit(arten):
        return [p for art in arten for p in personen if p["art"] == art]

    return {
        "oben": [g for arten in OBEN if (g := mit(arten))],
        "neben": mit(NEBEN),
        "unten": [g for arten in UNTEN if (g := mit(arten))],
        "kreise": [(name, g) for name, arten in KREISE if (g := mit(arten))],
    }


def artengruppen() -> list[tuple[str, list[tuple[str, str]]]]:
    """Alle Arten von Beziehungen für die Auswahl, gruppiert wie in der Anzeige."""
    anderswo = {art for _, arten in KREISE for art in arten}
    familie = ("Familie", [art for art in bez.ARTEN if art not in anderswo])
    return [(name, [(art, bez.bezeichnung(art)) for art in arten]) for name, arten in (familie, *KREISE)]


def routen(
    verwaltung: Verwaltung, store: Store, oidc: Oidc, pruefer: Pruefer, nutzer: str, origin: str
) -> list:
    vorlagen = Environment(
        loader=PackageLoader("peoplebase", "seiten"), autoescape=True, undefined=StrictUndefined
    )
    vorlagen.filters |= {
        "datum": datum,
        "kennung": kennung,
        "zeitpunkt": zeitpunkt,
        "in_tagen": in_tagen,
        "alter": alter,
        "initialen": initialen,
        "uhrzeit": uhrzeit,
    }

    def seite(name: str, status: int = 200, **werte) -> HTMLResponse:
        return HTMLResponse(vorlagen.get_template(name).render(**werte), status)

    def meldung(text: str, status: int, **werte) -> HTMLResponse:
        return seite("meldung.html", status, text=text, **werte)

    def zurueck(pfad: str) -> RedirectResponse:
        return RedirectResponse(pfad, 303)

    def hinweis(request) -> str | None:
        """Was gerade geklappt hat. Erscheint einmal auf der nächsten Seite."""
        return request.session.pop("hinweis", None)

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
                    return meldung("Die Datei ist zu groß, möglich sind 20 MB.", 413)
                werte = (await request.form()).multi_items()
                f = FormData([(k, w if isinstance(w, str) else await w.read()) for k, w in werte])
            try:
                return await run_in_threadpool(funktion, request, f)
            except NichtGefunden as fehler:
                return meldung(str(fehler), 404)
            except Konflikt as fehler:
                return meldung(str(fehler), 409)
            except (Ungueltig, KeyError, ValueError) as fehler:
                return meldung(str(fehler), 400)

        return endpunkt

    # --- Anmeldung ---

    def anmelden(request):
        try:
            ziel, merken = oidc.beginnen()
        except (httpx.HTTPError, AnmeldungFehlgeschlagen):
            return meldung("Der Anmeldedienst ist gerade nicht erreichbar.", 502)
        request.session.clear()
        request.session["anmeldung"] = merken
        return RedirectResponse(ziel, 303)

    def rueckkehr(request):
        merken = request.session.pop("anmeldung", None)
        if not merken or request.query_params.get("state") != merken["state"]:
            return meldung("Diese Anmeldung ist abgelaufen. Bitte beginne neu.", 400, anmelden=True)
        try:
            sub = oidc.abschliessen(request.query_params.get("code", ""), merken)
        except (httpx.HTTPError, AnmeldungFehlgeschlagen):
            return meldung(
                "Die Anmeldung hat nicht geklappt. Bitte versuche es noch einmal.", 400, anmelden=True
            )
        if not nutzer or sub != nutzer:
            return meldung(
                f"Dieses Konto hat hier keinen Zugang. Seine Kennung ist {sub}."
                " Soll es den Zugang bekommen, trage sie als OIDC_NUTZER ein.",
                403,
                anmelden=True,
            )
        request.session.clear()
        request.session["sitzung"] = store.sitzung_beginnen(sub, SITZUNGSDAUER)
        return zurueck("/")

    def abmelden(request):
        store.sitzung_beenden(request.session.get("sitzung", ""))
        request.session.clear()
        return meldung("Du bist abgemeldet.", 200, anmelden=True)

    # --- Kontakte ---

    def start(request, _):
        suche = request.query_params.get("suche", "").strip()
        kontakte = verwaltung.liste(suche)
        return seite(
            "liste.html",
            anzahl=len(kontakte),
            register=register(kontakte),
            suche=suche,
            geburtstage=[] if suche else verwaltung.geburtstage(30),
            hinweis=hinweis(request),
        )

    def kontakt(request, _):
        uid = uid_aus(request.path_params["uid"])
        k = verwaltung.kontakt(uid)
        andere = [a for a in verwaltung.liste() if a["uid"] != uid]
        return seite(
            "kontakt.html",
            k=k,
            andere=andere,
            umfeld=umfeld(k["beziehungen"], {a["uid"]: a for a in andere}),
            artengruppen=artengruppen(),
            verlauf=verwaltung.verlauf(uid, 10),
            hinweis=hinweis(request),
        )

    def formularseite(k: dict | None, eingabe: dict, status: int = 200, fehler: str = "", anders=()):
        return seite(
            "bearbeiten.html",
            status,
            k=k,
            e=eingabe,
            fehler=fehler,
            anders=anders,
            monate=list(enumerate(MONATE, 1)),
            labels=["Mobil", "Privat", "Arbeit", "Fax"],
        )

    def neu(request, f):
        if request.method == "GET":
            return formularseite(None, formular.LEER)
        eingabe = formular.aus_formular(f)
        try:
            uid = verwaltung.anlegen(formular.felder(eingabe), WER)
        except Ungueltig as fehler:
            return formularseite(None, eingabe, 400, str(fehler))
        request.session["hinweis"] = "Kontakt angelegt."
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
            anders = [(BEZEICHNUNGEN[x], als_text(x, k[x])) for x in felder if k[x] != felder[x]]
            return formularseite(k, eingabe, 409, anders=anders)
        request.session["hinweis"] = "Gespeichert."
        return zurueck(f"/kontakt/{kennung(uid)}")

    def loeschen(request, _):
        uid = uid_aus(request.path_params["uid"])
        name = verwaltung.kontakt(uid)["name"]
        verwaltung.loeschen(uid, WER)
        request.session["hinweis"] = f"{name} ist gelöscht."
        return zurueck("/")

    def foto_setzen(request, f):
        uid = uid_aus(request.path_params["uid"])
        if f.get("entfernen") == "ja":
            verwaltung.foto_setzen(uid, None, WER)
            request.session["hinweis"] = "Foto entfernt."
        else:
            bild = f.get("foto")
            verwaltung.foto_setzen(uid, bild if isinstance(bild, bytes) else b"", WER)
            request.session["hinweis"] = "Foto gespeichert."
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
        return Response(bild, media_type=art) if art else PlainTextResponse("Kein Foto", 404)

    # --- Verlauf, Zugänge, Export ---

    def verlauf(request, _):
        return seite(
            "verlauf.html",
            tage=nach_tagen(verwaltung.verlauf()),
            vorhanden={k["uid"] for k in verwaltung.liste()},
            hinweis=hinweis(request),
        )

    def wiederherstellen(request, _):
        verwaltung.wiederherstellen(request.path_params["nummer"], WER)
        request.session["hinweis"] = "Änderung zurückgenommen."
        return zurueck("/verlauf")

    def zugangsseite(request, neu: dict | None = None):
        return seite(
            "zugaenge.html",
            zugaenge=store.schluessel(),
            neu=neu,
            origin=origin,
            benutzer=BENUTZER,
            hinweis=hinweis(request),
        )

    def zugaenge(request, f):
        if request.method == "GET":
            return zugangsseite(request)
        name = " ".join(f.get("name", "").split())[:60]
        if not name or f.get("art") not in ("dav", "api", "api-lesen"):
            raise Ungueltig("Bitte gib dem Zugang einen Namen.")
        return zugangsseite(
            request, {"name": name, "art": f["art"], "klartext": store.schluessel_anlegen(name, f["art"])}
        )

    def widerrufen(request, _):
        store.schluessel_widerrufen(request.path_params["nummer"])
        request.session["hinweis"] = "Zugang widerrufen."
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
        Mount("/statisch", StaticFiles(directory=Path(__file__).parent / "statisch")),
        Route("/anmelden", anmelden),
        Route("/anmelden/zurueck", rueckkehr),
        Route("/abmelden", abmelden, methods=["POST"]),
        Route("/", geschuetzt(start)),
        Route("/neu", geschuetzt(neu), methods=["GET", "POST"]),
        Route(uid, geschuetzt(kontakt)),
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
        Route("/export", export),
    ]
