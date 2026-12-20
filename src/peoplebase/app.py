"""Puts the app together: web interface, MCP endpoint and sync in one service."""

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

from .auth import Oidc, TokenVerifier
from .dav import Dav
from .mcp_server import create_mcp_server
from .service import ContactService
from .store import Store
from .web import SESSION_DURATION, SecurityMiddleware, routes


@dataclass(frozen=True)
class Settings:
    origin: str
    data_dir: Path
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: str
    oidc_subject: str = ""
    mcp_oidc_issuer: str = ""  # a client of their own for AI agents, optional
    mcp_oidc_client_id: str = ""
    version: str = "development"

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        required = ("ORIGIN", "OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET")
        if missing := [name for name in required if not env.get(name)]:
            raise SystemExit(f"Missing settings: {', '.join(missing)}")
        origin = env["ORIGIN"].rstrip("/")
        parts = urlsplit(origin)
        if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
            raise SystemExit("ORIGIN has to start with https://.")
        issuer, agent_issuer = env["OIDC_ISSUER"], env.get("MCP_OIDC_ISSUER", "")
        agent_client_id = env.get("MCP_OIDC_CLIENT_ID", "")
        if bool(agent_issuer) != bool(agent_client_id):
            raise SystemExit("MCP_OIDC_ISSUER and MCP_OIDC_CLIENT_ID belong together: set both or neither.")
        if agent_issuer == issuer:
            raise SystemExit(
                "MCP_OIDC_ISSUER has to be the client's own issuer, not the one from OIDC_ISSUER."
            )
        # OIDC_SUBJECT counts for both. At another provider somebody else could have the same ID.
        if agent_issuer and urlsplit(agent_issuer)[:2] != urlsplit(issuer)[:2]:
            raise SystemExit("MCP_OIDC_ISSUER has to be at the same provider as OIDC_ISSUER.")
        return cls(
            origin=origin,
            data_dir=Path(env.get("DATA_DIR", "data")),
            oidc_issuer=issuer,
            oidc_client_id=env["OIDC_CLIENT_ID"],
            oidc_client_secret=env["OIDC_CLIENT_SECRET"],
            oidc_subject=env.get("OIDC_SUBJECT", ""),
            mcp_oidc_issuer=agent_issuer,
            mcp_oidc_client_id=agent_client_id,
            version=env.get("APP_VERSION") or cls.version,
        )


def create_app(settings: Settings, dav: Dav | None = None, store: Store | None = None) -> Starlette:
    store = store or Store(settings.data_dir)
    dav = dav or Dav(settings.data_dir, store)
    service = ContactService(dav, store)
    oidc = Oidc(settings.oidc_issuer, settings.oidc_client_id, settings.oidc_client_secret, settings.origin)
    programs = oidc
    if settings.mcp_oidc_issuer:
        programs = Oidc(settings.mcp_oidc_issuer, settings.mcp_oidc_client_id, "", settings.origin)
    verifier = TokenVerifier(programs, settings.oidc_subject, store)
    mcp = create_mcp_server(service, verifier, settings.origin, programs.issuer, settings.version)
    mcp_app = mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[urlsplit(settings.origin).netloc], allowed_origins=[settings.origin]
        ),
    )

    @asynccontextmanager
    async def lifespan(_):
        async with mcp.session_manager.run():
            yield

    async def to_dav(_):
        return RedirectResponse(settings.origin + "/dav/", 308)

    async def health(_):
        return JSONResponse({"ok": True})

    https = settings.origin.startswith("https://")
    return Starlette(
        routes=[
            Route("/healthz", health),
            Route("/.well-known/carddav", to_dav, methods=["GET", "PROPFIND", "OPTIONS"]),
            Route("/.well-known/caldav", to_dav, methods=["GET", "PROPFIND", "OPTIONS"]),
            Mount("/dav", WSGIMiddleware(dav)),
            *routes(
                service,
                store,
                oidc,
                verifier,
                settings.oidc_subject,
                settings.origin,
                settings.version,
                settings.mcp_oidc_client_id,
            ),
            Mount("/", mcp_app),
        ],
        middleware=[
            Middleware(SecurityMiddleware, origin=settings.origin),
            Middleware(
                SessionMiddleware,
                secret_key=_session_secret(settings.data_dir),
                session_cookie="__Host-peoplebase" if https else "peoplebase",
                max_age=int(SESSION_DURATION.total_seconds()),
                same_site="lax",
                https_only=https,
            ),
        ],
        lifespan=lifespan,
    )


def _session_secret(folder: Path) -> str:
    file = folder / "session-secret"
    if not file.exists():
        file.touch(0o600)
        file.write_text(secrets.token_urlsafe(48))
    return file.read_text()
