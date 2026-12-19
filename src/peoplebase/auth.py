"""Anmeldung: OpenID Connect im Browser, OAuth-Tokens und API-Schlüssel für Programme."""

import base64
import hashlib
import logging
import secrets
from functools import cached_property

import httpx
import jwt
from mcp.server.auth.provider import AccessToken
from starlette.concurrency import run_in_threadpool

from .store import Store

VERFAHREN = ["RS256", "RS384", "RS512", "PS256", "ES256", "ES384", "EdDSA"]

log = logging.getLogger(__name__)


class AnmeldungFehlgeschlagen(Exception):
    pass


class Oidc:
    def __init__(self, issuer: str, client_id: str, client_secret: str, origin: str):
        self.issuer, self.client_id, self._secret = issuer, client_id, client_secret
        self.origin = origin
        self.rueckkehr = origin + "/anmelden/zurueck"

    @cached_property
    def _angaben(self) -> dict:
        antwort = httpx.get(self.issuer.rstrip("/") + "/.well-known/openid-configuration", timeout=10)
        antwort.raise_for_status()
        angaben = antwort.json()
        if angaben["issuer"] != self.issuer:
            raise AnmeldungFehlgeschlagen(f"Der Anmeldedienst nennt sich {angaben['issuer']!r}.")
        return angaben

    @cached_property
    def _schluessel(self) -> jwt.PyJWKClient:
        return jwt.PyJWKClient(self._angaben["jwks_uri"], timeout=10)

    def beginnen(self) -> tuple[str, dict]:
        """Adresse beim Anmeldedienst und die Werte, die bis zur Rückkehr gemerkt werden."""
        merken = {
            "state": secrets.token_urlsafe(),
            "nonce": secrets.token_urlsafe(),
            "pkce": secrets.token_urlsafe(48),
        }
        ziel = httpx.URL(
            self._angaben["authorization_endpoint"],
            params={
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": self.rueckkehr,
                "scope": "openid profile",
                "state": merken["state"],
                "nonce": merken["nonce"],
                "code_challenge": _challenge(merken["pkce"]),
                "code_challenge_method": "S256",
            },
        )
        return str(ziel), merken

    def abschliessen(self, code: str, merken: dict) -> str:
        """Tauscht den Code ein und gibt die Kennung (`sub`) des Kontos zurück."""
        antwort = httpx.post(
            self._angaben["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.rueckkehr,
                "code_verifier": merken["pkce"],
            },
            auth=(self.client_id, self._secret),
            timeout=10,
        )
        if antwort.status_code != 200:
            raise AnmeldungFehlgeschlagen("Der Anmeldedienst hat den Code abgelehnt.")
        angaben = self._pruefen(antwort.json()["id_token"], [self.client_id])
        if not secrets.compare_digest(str(angaben.get("nonce", "")), merken["nonce"]):
            raise AnmeldungFehlgeschlagen("Die Antwort gehört nicht zu dieser Anmeldung.")
        return angaben["sub"]

    def zugriffstoken(self, token: str) -> dict:
        angaben = self._pruefen(token, [self.client_id, self.origin + "/mcp"])
        if "nonce" in angaben or "at_hash" in angaben:
            raise AnmeldungFehlgeschlagen("Ein ID-Token ist kein Zugriffstoken.")
        return angaben

    def _pruefen(self, token: str, empfaenger: list[str]) -> dict:
        try:
            return jwt.decode(
                token,
                self._schluessel.get_signing_key_from_jwt(token).key,
                algorithms=VERFAHREN,
                audience=empfaenger,
                issuer=self.issuer,
                leeway=30,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except (jwt.PyJWTError, TypeError, ValueError) as fehler:
            raise AnmeldungFehlgeschlagen(str(fehler)) from fehler


def _challenge(pkce: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(pkce.encode()).digest()).decode().rstrip("=")


class Pruefer:
    """Prüft Bearer-Tokens: eigene API-Schlüssel oder OAuth-Tokens des Besitzers."""

    def __init__(self, oidc: Oidc, nutzer: str, store: Store):
        self.oidc, self.nutzer, self.store = oidc, nutzer, store

    async def verify_token(self, token: str) -> AccessToken | None:
        return await run_in_threadpool(self.pruefen, token)

    def pruefen(self, token: str) -> AccessToken | None:
        if token.startswith("pb_"):
            s = self.store.schluessel_pruefen(token, "api", "api-lesen")
            if s is None:
                return None
            rechte = ["lesen"] if s["art"] == "api-lesen" else ["lesen", "schreiben"]
            return AccessToken(token=token, client_id=s["name"], scopes=rechte)
        try:
            angaben = self.oidc.zugriffstoken(token)
        except (AnmeldungFehlgeschlagen, httpx.HTTPError) as fehler:
            log.warning("OAuth-Token abgelehnt: %s", fehler)
            return None
        if not self.nutzer or angaben["sub"] != self.nutzer:
            log.warning("OAuth-Token eines fremden Kontos abgelehnt")
            return None
        return AccessToken(
            token=token, client_id="KI (OAuth)", scopes=["lesen", "schreiben"], expires_at=angaben["exp"]
        )
