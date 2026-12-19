"""Ein kleiner OpenID-Connect-Anbieter für Tests, der sich wie Authentik verhält."""

import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.applications import Starlette
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route


class Anmeldedienst:
    client_id, client_secret = "peoplebase", "geheim"

    def __init__(self, adresse):
        self.adresse = adresse
        self.issuer = adresse + "/application/o/peoplebase/"
        self.schluessel = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.sub = "ich-selbst"
        self.codes = {}
        self.app = Starlette(
            routes=[
                Route("/application/o/peoplebase/.well-known/openid-configuration", self.discovery),
                Route("/authorize", self.authorize),
                Route("/token", self.token, methods=["POST"]),
                Route("/jwks", self.jwks),
            ]
        )

    def unterschreiben(self, schluessel=None, **angaben):
        jetzt = int(time.time())
        daten = {"iss": self.issuer, "aud": self.client_id, "sub": self.sub, "iat": jetzt, "exp": jetzt + 300}
        daten |= angaben
        return jwt.encode(daten, schluessel or self.schluessel, algorithm="RS256", headers={"kid": "k1"})

    async def discovery(self, _):
        return JSONResponse(
            {
                "issuer": self.issuer,
                "authorization_endpoint": self.adresse + "/authorize",
                "token_endpoint": self.adresse + "/token",
                "jwks_uri": self.adresse + "/jwks",
            }
        )

    async def jwks(self, _):
        oeffentlich = jwt.algorithms.RSAAlgorithm.to_jwk(self.schluessel.public_key(), as_dict=True)
        return JSONResponse({"keys": [{**oeffentlich, "kid": "k1", "use": "sig", "alg": "RS256"}]})

    async def authorize(self, request):
        q = request.query_params
        assert q["response_type"] == "code" and q["code_challenge_method"] == "S256"
        code = secrets.token_urlsafe()
        self.codes[code] = (q["code_challenge"], q["nonce"], q["redirect_uri"])
        return RedirectResponse(q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"]}))

    async def token(self, request):
        f = await request.form()
        zugang = base64.b64decode(request.headers["Authorization"].split()[1]).decode()
        challenge, nonce, ziel = self.codes.pop(f["code"], ("", "", ""))
        probe = (
            base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest())
            .decode()
            .rstrip("=")
        )
        if (
            zugang != f"{self.client_id}:{self.client_secret}"
            or probe != challenge
            or f["redirect_uri"] != ziel
        ):
            return JSONResponse({"error": "invalid_grant"}, 400)
        return JSONResponse(
            {
                "access_token": self.unterschreiben(),
                "token_type": "Bearer",
                "id_token": self.unterschreiben(nonce=nonce, at_hash="x"),
            }
        )
