"""The admin page: accounts and jobs. Like Vaultwarden, it has no account but a token of its own, `ADMIN_TOKEN`.

Its session is a cookie of its own, kept in memory: it opens no account's pages, and an account's session doesn't
open it. A restart signs the admin out.
"""

import base64
import hashlib
import hmac
import logging
import secrets
import time
from datetime import UTC, datetime

from starlette.concurrency import run_in_threadpool
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from .accounts import Accounts
from .i18n import current, q, t
from .jobs import Jobs
from .web import page, redirect

SESSION_SECONDS = 3600
MAX_FAILURES = 5  # per address, within
FAILURE_WINDOW = 900  # seconds
SCRYPT = {"n": 2**14, "r": 8, "p": 1}  # 16 MB, a twentieth of a second
TRIGGERS = {"start": q("At the start"), "night": q("At night"), "hand": q("By hand")}

log = logging.getLogger(__name__)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4))


def hash_token(token: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(token.encode(), salt=salt, **SCRYPT)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${_b64(salt)}${_b64(digest)}"


def token_matches(token: str, configured: str) -> bool:
    """`configured` is either the token itself or what `hash_token` made of it."""
    if not configured.startswith("scrypt$"):
        return hmac.compare_digest(token.encode(), configured.encode())
    _, n, r, p, salt, digest = configured.split("$")
    given = hashlib.scrypt(token.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), maxmem=2**26)
    return hmac.compare_digest(given, _unb64(digest))


def _check_configured(configured: str) -> None:
    if not configured.startswith("scrypt$"):
        log.warning("ADMIN_TOKEN is in plain text. `peoplebase admin-token` makes a hash of it.")
    elif configured.count("$") != 5:
        raise SystemExit(
            "ADMIN_TOKEN isn't a complete hash. In a Compose file every $ has to be written as $$."
        )


def _size(folder) -> str:
    total = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
    text = f"{total / 1_000_000:.1f} MB" if total >= 1_000_000 else f"{total // 1000} kB"
    return text.replace(".", ",") if current() == "de" else text


def _seconds(start: str, end: str) -> float:
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def overview(accounts: Accounts) -> list[dict]:
    """Numbers only. Nothing of what is in anybody's contacts."""
    rows = []
    for account in accounts.all():
        keys = account.store.list_keys()
        times = [account.store.last_change(), *(k["last_used"] for k in keys)]
        rows.append(
            {
                "name": account.store.name,
                "id": account.id[:8],
                "contacts": len(account.service.contacts()),
                "devices": len(keys),
                "last_active": max(filter(None, times), default=None),
                "size": _size(accounts.folder / account.id),
            }
        )
    return sorted(rows, key=lambda row: row["name"].casefold())


def client_address(request, trusted_proxies: int) -> str:
    """Who is asking. Each trusted proxy adds one address at the end of X-Forwarded-For, so only these
    count: what comes before them the client can write itself."""
    direct = request.client.host if request.client else ""
    if not trusted_proxies:
        return direct
    added = [a.strip() for value in request.headers.getlist("x-forwarded-for") for a in value.split(",")]
    added = [a for a in added if a]
    return added[-trusted_proxies] if len(added) >= trusted_proxies else direct


def admin_routes(
    configured: str, accounts: Accounts, jobs: Jobs, https: bool, trusted_proxies: int = 0
) -> list[Route]:
    async def not_found(_):
        return PlainTextResponse("Not Found", 404)

    if not configured:
        return [
            Route("/admin", not_found, methods=["GET", "POST"]),
            Route("/admin/{_:path}", not_found, methods=["GET", "POST"]),
        ]
    _check_configured(configured)
    cookie = "__Host-peoplebase-admin" if https else "peoplebase-admin"
    sessions: dict[str, float] = {}  # hash of the secret -> when it ends
    failures: dict[str, list[float]] = {}  # address -> times of wrong tokens

    def signed_in(request) -> bool:
        key = hashlib.sha256(request.cookies.get(cookie, "").encode()).hexdigest()
        return sessions.get(key, 0) > time.time()

    def sign_in_page(status: int = 200, error: str = ""):
        return page("admin.html", status, signed_in=False, error=error)

    async def show(request):
        if not signed_in(request):
            return sign_in_page()
        rows = await run_in_threadpool(overview, accounts)
        now = datetime.now(UTC)
        return page(
            "admin.html",
            signed_in=True,
            accounts=rows,
            jobs=[
                {
                    "job": job,
                    "running": jobs.running(job.name),
                    "next": job.next_time and job.next_time(now).isoformat(timespec="seconds"),
                }
                for job in jobs.jobs.values()
            ],
            runs=[
                {
                    **run,
                    "title": jobs.jobs[run["job"]].title,
                    "summary": jobs.jobs[run["job"]].summary,
                    "seconds": round(_seconds(run["started"], run["finished"])),
                }
                for run in jobs.finished()
                if run["job"] in jobs.jobs
            ],
            triggers=TRIGGERS,
            notice=request.query_params.get("notice", ""),
        )

    async def login(request):
        address = client_address(request, trusted_proxies)
        since = time.time() - FAILURE_WINDOW
        for gone in [key for key, moments in failures.items() if all(m <= since for m in moments)]:
            del failures[gone]
        recent = failures.setdefault(address, [])
        recent[:] = [moment for moment in recent if moment > since]
        if len(recent) >= MAX_FAILURES:
            return sign_in_page(429, t("Too many wrong tries. Please wait a quarter of an hour."))
        # Counted before checking, so tries sent at the same time can't all slip through.
        attempt = time.time()
        recent.append(attempt)
        token = str((await request.form()).get("token", ""))
        if not await run_in_threadpool(token_matches, token, configured):
            return sign_in_page(401, t("That token is wrong."))
        recent.remove(attempt)
        secret = secrets.token_urlsafe(32)
        for ended in [key for key, end in sessions.items() if end < time.time()]:
            del sessions[ended]
        sessions[hashlib.sha256(secret.encode()).hexdigest()] = time.time() + SESSION_SECONDS
        response = redirect("/admin")
        response.set_cookie(
            cookie, secret, max_age=SESSION_SECONDS, httponly=True, secure=https, samesite="strict"
        )
        return response

    async def logout(request):
        sessions.pop(hashlib.sha256(request.cookies.get(cookie, "").encode()).hexdigest(), None)
        response = redirect("/admin")
        response.delete_cookie(cookie, httponly=True, secure=https, samesite="strict")
        return response

    async def run_now(request):
        name = request.path_params["name"]
        if not signed_in(request):
            return sign_in_page(401)
        if name not in jobs.jobs:
            return await not_found(request)
        return redirect("/admin?notice=" + ("started" if jobs.start(name) else "busy"))

    return [
        Route("/admin", show),
        Route("/admin/login", login, methods=["POST"]),
        Route("/admin/logout", logout, methods=["POST"]),
        Route("/admin/jobs/{name}/run", run_now, methods=["POST"]),
    ]
