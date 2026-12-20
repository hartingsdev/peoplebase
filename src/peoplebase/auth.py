"""Sign-in: OpenID Connect in the browser, OAuth tokens and API keys for programs."""

import base64
import hashlib
import logging
import secrets
from functools import cached_property

import httpx
import jwt
from mcp.server.auth.provider import AccessToken
from starlette.concurrency import run_in_threadpool

from .accounts import Accounts
from .store import AI

ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "ES256", "ES384", "EdDSA"]

log = logging.getLogger(__name__)


class SignInFailed(Exception):
    pass


class Oidc:
    def __init__(self, issuer: str, client_id: str, client_secret: str, origin: str):
        self.issuer, self.client_id, self._secret = issuer, client_id, client_secret
        self.origin = origin
        self.callback_url = origin + "/login/callback"

    @cached_property
    def _configuration(self) -> dict:
        response = httpx.get(self.issuer.rstrip("/") + "/.well-known/openid-configuration", timeout=10)
        response.raise_for_status()
        configuration = response.json()
        if configuration["issuer"] != self.issuer:
            raise SignInFailed(f"The identity provider calls itself {configuration['issuer']!r}.")
        return configuration

    @cached_property
    def _signing_keys(self) -> jwt.PyJWKClient:
        return jwt.PyJWKClient(self._configuration["jwks_uri"], timeout=10)

    def begin(self) -> tuple[str, dict]:
        """The address at the identity provider, and the values to remember until the user comes back."""
        pending = {
            "state": secrets.token_urlsafe(),
            "nonce": secrets.token_urlsafe(),
            "pkce": secrets.token_urlsafe(48),
        }
        target = httpx.URL(
            self._configuration["authorization_endpoint"],
            params={
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": self.callback_url,
                "scope": "openid profile",
                "state": pending["state"],
                "nonce": pending["nonce"],
                "code_challenge": _challenge(pending["pkce"]),
                "code_challenge_method": "S256",
            },
        )
        return str(target), pending

    def finish(self, code: str, pending: dict) -> dict:
        """Exchanges the code and returns what the identity provider says about the person, `sub` is the ID."""
        response = httpx.post(
            self._configuration["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.callback_url,
                "code_verifier": pending["pkce"],
            },
            auth=(self.client_id, self._secret),
            timeout=10,
        )
        if response.status_code != 200:
            raise SignInFailed("The identity provider rejected the code.")
        claims = self._decode(response.json()["id_token"], [self.client_id])
        if not secrets.compare_digest(str(claims.get("nonce", "")), pending["nonce"]):
            raise SignInFailed("The response doesn't belong to this sign-in.")
        return claims

    def access_token_claims(self, token: str) -> dict:
        claims = self._decode(token, [self.client_id, self.origin + "/mcp"])
        if "nonce" in claims or "at_hash" in claims:
            raise SignInFailed("An ID token is not an access token.")
        return claims

    def _decode(self, token: str, audience: list[str]) -> dict:
        try:
            claims = jwt.decode(
                token,
                self._signing_keys.get_signing_key_from_jwt(token).key,
                algorithms=ALGORITHMS,
                audience=audience,
                issuer=self.issuer,
                leeway=30,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
            claims["sub"].encode()  # fails for halves of characters
        except (jwt.PyJWTError, TypeError, ValueError) as error:
            raise SignInFailed(str(error)) from error
        if not claims["sub"].strip():  # otherwise everyone without an ID would share one account
            raise SignInFailed("The identity provider doesn't say who this is.")
        return claims


def _challenge(pkce: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(pkce.encode()).digest()).decode().rstrip("=")


class TokenVerifier:
    """Checks bearer tokens: our own API keys or OAuth tokens. `subject` of the result is the ID of the account."""

    def __init__(self, oidc: Oidc, accounts: Accounts):
        self.oidc, self.accounts = oidc, accounts

    async def verify_token(self, token: str) -> AccessToken | None:
        return await run_in_threadpool(self.check, token)

    def check(self, token: str) -> AccessToken | None:
        if token.startswith("pb_"):
            found = self.accounts.with_key(token, "api", "api-read")
            if found is None:
                return None
            account, key = found
            scopes = ["read"] if key["kind"] == "api-read" else ["read", "write"]
            return AccessToken(token=token, client_id=key["name"], scopes=scopes, subject=account.id)
        try:
            claims = self.oidc.access_token_claims(token)
        except (SignInFailed, httpx.HTTPError) as error:
            log.warning("OAuth token rejected: %s", error)
            return None
        account = self.accounts.known(claims["sub"])
        if account is None:
            log.warning("OAuth token rejected: this person has never signed in with the browser")
            return None
        scopes = ["read", "write"]
        return AccessToken(
            token=token, client_id=AI, scopes=scopes, expires_at=claims["exp"], subject=account.id
        )
