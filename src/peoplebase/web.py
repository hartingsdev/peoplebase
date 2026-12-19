"""Weboberfläche: ansehen und nachpflegen."""

import base64
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from jinja2 import Environment, PackageLoader, StrictUndefined
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import beziehungen as bez
from .auth import AnmeldungFehlgeschlagen, Oidc, Pruefer
from .dav import BENUTZER, Konflikt
from .service import NichtGefunden, Verwaltung
from .store import Store
from .vcard import Ungueltig, bildart

SITZUNGSDAUER = timedelta(days=30)
ZEITZONE = ZoneInfo("Europe/Berlin")
MONATE = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()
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
    }

    def seite(name: str, status: int = 200, **werte) -> HTMLResponse:
        return HTMLResponse(vorlagen.get_template(name).render(**werte), status)

    def meldung(text: str, status: int, **werte) -> HTMLResponse:
        return seite("meldung.html", status, text=text, **werte)

    def zurueck(pfad: str) -> RedirectResponse:
        return RedirectResponse(pfad, 303)

    def angemeldet(request) -> bool:
        return bool(nutzer) and store.sitzung(request.session.get("sitzung", "")) == nutzer

    def geschuetzt(funktion):
        """Anmeldung verlangen, Formular einlesen, Fachfehler als Seite zeigen."""

        async def endpunkt(request):
            if not angemeldet(request):
                return zurueck("/anmelden")
            formular = {}
            if request.method == "POST":
                formular = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
            try:
                return await run_in_threadpool(funktion, request, formular)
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
        return seite(
            "liste.html",
            kontakte=verwaltung.liste(suche),
            suche=suche,
            geburtstage=[] if suche else verwaltung.geburtstage(30),
        )

    def kontaktseite(uid: str, status: int = 200, eingabe: dict | None = None):
        k = verwaltung.kontakt(uid)
        return seite(
            "kontakt.html",
            status,
            k=k,
            eingabe=eingabe,
            andere=[a for a in verwaltung.liste() if a["uid"] != uid],
            arten=[(art, bez.bezeichnung(art)) for art in bez.ARTEN],
            verlauf=verwaltung.verlauf(uid, 10),
        )

    def kontakt(request, _):
        return kontaktseite(uid_aus(request.path_params["uid"]))

    def nachpflegen(request, f):
        uid = uid_aus(request.path_params["uid"])
        angaben = {
            "kennengelernt": f.get("kennengelernt", ""),
            "notiz": f.get("notiz", ""),
            "geschlecht": f.get("geschlecht", ""),
            "verstorben": f.get("verstorben") == "ja",
        }
        try:
            verwaltung.aendern(uid, angaben, f["stand"], "Weboberfläche")
        except Konflikt:
            return kontaktseite(uid, 409, angaben)
        return zurueck(f"/kontakt/{kennung(uid)}")

    def beziehung_neu(request, f):
        uid = uid_aus(request.path_params["uid"])
        verwaltung.beziehung_setzen(f["person"], f["art"], uid, "Weboberfläche")
        return zurueck(f"/kontakt/{kennung(uid)}#beziehungen")

    def beziehung_weg(request, _):
        verwaltung.beziehung_entfernen(request.path_params["nummer"], "Weboberfläche")
        return zurueck(f"/kontakt/{request.path_params['uid']}#beziehungen")

    def foto(request, _):
        bild = verwaltung.foto(uid_aus(request.path_params["uid"])) or b""
        art = bildart(bild)
        return Response(bild, media_type=art) if art else PlainTextResponse("Kein Foto", 404)

    # --- Verlauf, Zugänge, Export ---

    def verlauf(request, _):
        return seite("verlauf.html", verlauf=verwaltung.verlauf())

    def wiederherstellen(request, _):
        verwaltung.wiederherstellen(request.path_params["nummer"], "Weboberfläche")
        return zurueck("/verlauf")

    def zugangsseite(neu: dict | None = None):
        return seite("zugaenge.html", zugaenge=store.schluessel(), neu=neu, origin=origin, benutzer=BENUTZER)

    def zugaenge(request, f):
        if request.method == "GET":
            return zugangsseite()
        name = " ".join(f.get("name", "").split())[:60]
        if not name or f.get("art") not in ("dav", "api", "api-lesen"):
            raise Ungueltig("Bitte gib dem Zugang einen Namen.")
        return zugangsseite(
            {"name": name, "art": f["art"], "klartext": store.schluessel_anlegen(name, f["art"])}
        )

    def widerrufen(request, _):
        store.schluessel_widerrufen(request.path_params["nummer"])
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
        Route(uid, geschuetzt(kontakt)),
        Route(uid, geschuetzt(nachpflegen), methods=["POST"]),
        Route(uid + "/foto", geschuetzt(foto)),
        Route(uid + "/beziehung", geschuetzt(beziehung_neu), methods=["POST"]),
        Route(uid + "/beziehung/{nummer:int}/entfernen", geschuetzt(beziehung_weg), methods=["POST"]),
        Route("/verlauf", geschuetzt(verlauf)),
        Route("/verlauf/{nummer:int}/wiederherstellen", geschuetzt(wiederherstellen), methods=["POST"]),
        Route("/zugaenge", geschuetzt(zugaenge), methods=["GET", "POST"]),
        Route("/zugaenge/{nummer:int}/widerrufen", geschuetzt(widerrufen), methods=["POST"]),
        Route("/export", export),
    ]
