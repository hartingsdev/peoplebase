"""Setzt die Anwendung zusammen: Oberfläche, KI-Schnittstelle und Abgleich in einem Dienst."""

import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from a2wsgi import WSGIMiddleware
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Mount, Route

from .auth import Oidc, Pruefer
from .dav import Dav
from .mcp_server import ki_server
from .service import Verwaltung
from .store import Store
from .web import SITZUNGSDAUER, Schutz, routen


@dataclass(frozen=True)
class Einstellungen:
    origin: str
    daten: Path
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: str
    oidc_nutzer: str = ""

    @classmethod
    def aus_umgebung(cls, umgebung=os.environ) -> "Einstellungen":
        noetig = ("ORIGIN", "OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET")
        if fehlend := [n for n in noetig if not umgebung.get(n)]:
            raise SystemExit(f"Missing settings: {', '.join(fehlend)}")
        origin = umgebung["ORIGIN"].rstrip("/")
        teile = urlsplit(origin)
        if teile.scheme != "https" and teile.hostname not in ("localhost", "127.0.0.1"):
            raise SystemExit("ORIGIN has to start with https://.")
        return cls(
            origin=origin,
            daten=Path(umgebung.get("DATEN", "data")),
            oidc_issuer=umgebung["OIDC_ISSUER"],
            oidc_client_id=umgebung["OIDC_CLIENT_ID"],
            oidc_client_secret=umgebung["OIDC_CLIENT_SECRET"],
            oidc_nutzer=umgebung.get("OIDC_NUTZER", ""),
        )


def anwendung(e: Einstellungen, dav: Dav | None = None, store: Store | None = None) -> Starlette:
    store = store or Store(e.daten)
    dav = dav or Dav(e.daten, store)
    verwaltung = Verwaltung(dav, store)
    oidc = Oidc(e.oidc_issuer, e.oidc_client_id, e.oidc_client_secret, e.origin)
    pruefer = Pruefer(oidc, e.oidc_nutzer, store)
    ki = ki_server(verwaltung, pruefer, e.origin, e.oidc_issuer)
    ki_app = ki.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[urlsplit(e.origin).netloc], allowed_origins=[e.origin]
        ),
    )

    @asynccontextmanager
    async def lebensdauer(_):
        async with ki.session_manager.run():
            yield

    async def zum_abgleich(_):
        return RedirectResponse(e.origin + "/dav/", 308)

    async def lebenszeichen(_):
        return JSONResponse({"ok": True})

    https = e.origin.startswith("https://")
    return Starlette(
        routes=[
            Route("/healthz", lebenszeichen),
            Route("/.well-known/carddav", zum_abgleich, methods=["GET", "PROPFIND", "OPTIONS"]),
            Route("/.well-known/caldav", zum_abgleich, methods=["GET", "PROPFIND", "OPTIONS"]),
            Mount("/dav", WSGIMiddleware(dav)),
            *routen(verwaltung, store, oidc, pruefer, e.oidc_nutzer, e.origin),
            Mount("/", ki_app),
        ],
        middleware=[
            Middleware(Schutz, origin=e.origin),
            Middleware(
                SessionMiddleware,
                secret_key=_sitzungsgeheimnis(e.daten),
                session_cookie="__Host-peoplebase" if https else "peoplebase",
                max_age=int(SITZUNGSDAUER.total_seconds()),
                same_site="lax",
                https_only=https,
            ),
        ],
        lifespan=lebensdauer,
    )


def _sitzungsgeheimnis(ordner: Path) -> str:
    datei = ordner / "sitzungsgeheimnis"
    if not datei.exists():
        datei.touch(0o600)
        datei.write_text(secrets.token_urlsafe(48))
    return datei.read_text()
