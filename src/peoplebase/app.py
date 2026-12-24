"""Puts the app together: web interface, MCP endpoint and sync in one service."""

import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import jwt
from a2wsgi import WSGIMiddleware
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Mount, Route

from .accounts import Accounts
from .admin import admin_routes
from .auth import Oidc, TokenVerifier
from .feedback import GitHubApp
from .i18n import plural, q
from .jobs import Job, Jobs, next_three
from .mcp_server import create_mcp_server
from .store import TIMEZONE
from .web import SESSION_DURATION, SecurityMiddleware, for_programs, site

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    origin: str
    data_dir: Path
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: str
    mcp_oidc_issuer: str = ""  # a client of their own for AI agents, optional
    mcp_oidc_client_id: str = ""
    version: str = "development"
    admin_token: str = ""  # the admin page is off without it
    trusted_proxies: int = 0  # how many proxies in front add to X-Forwarded-For
    feedback_app_id: str = ""  # a GitHub App that creates issues, optional
    feedback_app_key: str = ""  # its private key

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
        # The ID of a person decides about the account. At another provider somebody else could have the same.
        if agent_issuer and urlsplit(agent_issuer)[:2] != urlsplit(issuer)[:2]:
            raise SystemExit("MCP_OIDC_ISSUER has to be at the same provider as OIDC_ISSUER.")
        app_id, key_file = env.get("FEEDBACK_APP_ID", ""), env.get("FEEDBACK_APP_KEY_FILE", "")
        if bool(app_id) != bool(key_file):
            raise SystemExit(
                "FEEDBACK_APP_ID and FEEDBACK_APP_KEY_FILE belong together: set both or neither."
            )
        try:
            app_key = Path(key_file).read_text() if key_file else ""
        except (OSError, UnicodeError) as error:
            raise SystemExit(f"FEEDBACK_APP_KEY_FILE can't be read: {error}") from error
        if app_key:
            try:
                jwt.encode({}, app_key, algorithm="RS256")
            except (jwt.PyJWTError, TypeError, ValueError) as error:
                raise SystemExit("FEEDBACK_APP_KEY_FILE has to hold the private key, unencrypted.") from error
        return cls(
            origin=origin,
            data_dir=Path(env.get("DATA_DIR", "data")),
            oidc_issuer=issuer,
            oidc_client_id=env["OIDC_CLIENT_ID"],
            oidc_client_secret=env["OIDC_CLIENT_SECRET"],
            mcp_oidc_issuer=agent_issuer,
            mcp_oidc_client_id=agent_client_id,
            version=env.get("APP_VERSION") or cls.version,
            admin_token=env.get("ADMIN_TOKEN", ""),
            trusted_proxies=_number(env, "TRUSTED_PROXIES"),
            feedback_app_id=app_id,
            feedback_app_key=app_key,
        )


def create_app(settings: Settings, accounts: Accounts | None = None) -> Starlette:
    accounts = accounts or Accounts(settings.data_dir)
    oidc = Oidc(settings.oidc_issuer, settings.oidc_client_id, settings.oidc_client_secret, settings.origin)
    programs = oidc
    if settings.mcp_oidc_issuer:
        programs = Oidc(settings.mcp_oidc_issuer, settings.mcp_oidc_client_id, "", settings.origin)
    verifier = TokenVerifier(programs, accounts)
    mcp = create_mcp_server(accounts, verifier, settings.origin, programs.issuer, settings.version)
    mcp_app = mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[urlsplit(settings.origin).netloc], allowed_origins=[settings.origin]
        ),
    )
    github = None
    if settings.feedback_app_id:
        github = GitHubApp(settings.feedback_app_id, settings.feedback_app_key)
    agent_client_id = settings.mcp_oidc_client_id
    pages = site(accounts, oidc, verifier, settings.origin, settings.version, agent_client_id, github)
    jobs = Jobs(settings.data_dir, [erasing_job(accounts)])
    https = settings.origin.startswith("https://")

    @asynccontextmanager
    async def lifespan(_):
        first = True

        def erase():
            nonlocal first
            jobs.run(ERASING, "start" if first else "night")
            first = False

        nightly = asyncio.create_task(every_night(erase))
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            nightly.cancel()

    async def to_dav(_):
        return RedirectResponse(settings.origin + "/dav/", 308)

    async def everything_else(scope, receive, send):
        await (mcp_app if for_programs(scope["path"]) else pages)(scope, receive, send)

    async def health(_):
        return JSONResponse({"ok": True})

    return Starlette(
        routes=[
            Route("/healthz", health),
            *admin_routes(settings.admin_token, accounts, jobs, https, settings.trusted_proxies),
            Route("/.well-known/carddav", to_dav, methods=["GET", "PROPFIND", "OPTIONS"]),
            Route("/.well-known/caldav", to_dav, methods=["GET", "PROPFIND", "OPTIONS"]),
            Mount("/dav", WSGIMiddleware(accounts.sync)),
            Mount("/", everything_else),
        ],
        middleware=[
            Middleware(
                SessionMiddleware,
                secret_key=_session_secret(settings.data_dir),
                session_cookie="__Host-peoplebase" if https else "peoplebase",
                max_age=int(SESSION_DURATION.total_seconds()),
                same_site="lax",
                https_only=https,
            ),
            Middleware(SecurityMiddleware, origin=settings.origin),
        ],
        lifespan=lifespan,
    )


def erase_expired_everywhere(accounts: Accounts, now: datetime | None = None) -> dict:
    """How many were erased in which account, and where it failed."""
    erased, failed = {}, []
    for account in accounts.all():
        try:
            if n := account.service.erase_expired(now):
                erased[account.id] = n
        except Exception:  # the other accounts should still be tidied up
            log.exception("Deleted contacts of the account %s couldn't be erased", account.id)
            failed.append(account.id)
    return {"erased": erased, "failed": failed}


ERASING = "erase-deleted"


def erasing_job(accounts: Accounts) -> Job:
    def summary(result: dict) -> str:
        erased, failed = result["erased"], result["failed"]
        text = plural(sum(erased.values()), "Erased {n} deleted contact", "Erased {n} deleted contacts")
        if erased:
            text += " (" + ", ".join(f"{number[:8]}: {n}" for number, n in erased.items()) + ")"
        if failed:
            text += ". " + plural(
                len(failed), "{n} account failed, see the log", "{n} accounts failed, see the log"
            )
        return text

    return Job(
        ERASING,
        q("Erase deleted contacts"),
        q("Erases for good whoever was deleted more than 30 days ago, in every account."),
        q("When the app starts and every night at three"),
        lambda: erase_expired_everywhere(accounts),
        summary,
        next_three,
    )


async def every_night(job) -> None:
    """At the start, then every night at three."""
    while True:
        await run_in_threadpool(job)
        now = datetime.now(TIMEZONE)
        await asyncio.sleep((next_three(now) - now).total_seconds())


def _number(env, name: str) -> int:
    value = env.get(name, "0").strip() or "0"
    if not value.isdecimal():
        raise SystemExit(f"{name} has to be a number, for example 1.")
    return int(value)


def _session_secret(folder: Path) -> str:
    file = folder / "session-secret"
    if not file.exists():
        file.touch(0o600)
        file.write_text(secrets.token_urlsafe(48))
    return file.read_text()
