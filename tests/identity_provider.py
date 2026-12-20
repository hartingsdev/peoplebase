"""A small OpenID Connect provider for tests that behaves like Authentik."""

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


class IdentityProvider:
    client_id, client_secret = "peoplebase", "secret"
    agent_client_id = "peoplebase-agent"

    def __init__(self, address):
        self.address = address
        self.issuer = address + "/application/o/peoplebase/"
        self.agent_issuer = address + "/application/o/peoplebase-agent/"
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.sub, self.name, self.username = "the-owner", "Anna Muster", "anna"
        self.codes = {}
        self.app = Starlette(
            routes=[
                Route("/application/o/{app}/.well-known/openid-configuration", self.discovery),
                Route("/authorize", self.authorize),
                Route("/token", self.token, methods=["POST"]),
                Route("/jwks", self.jwks),
            ]
        )

    def sign(self, key=None, **extra):
        now = int(time.time())
        claims = {"iss": self.issuer, "aud": self.client_id, "sub": self.sub, "iat": now, "exp": now + 300}
        claims |= extra
        return jwt.encode(claims, key or self.key, algorithm="RS256", headers={"kid": "k1"})

    def sign_for_agent(self, **extra):
        return self.sign(**{"iss": self.agent_issuer, "aud": self.agent_client_id} | extra)

    async def discovery(self, request):
        return JSONResponse(
            {
                "issuer": f"{self.address}/application/o/{request.path_params['app']}/",
                "authorization_endpoint": self.address + "/authorize",
                "token_endpoint": self.address + "/token",
                "jwks_uri": self.address + "/jwks",
            }
        )

    async def jwks(self, _):
        public = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return JSONResponse({"keys": [{**public, "kid": "k1", "use": "sig", "alg": "RS256"}]})

    async def authorize(self, request):
        q = request.query_params
        assert q["response_type"] == "code" and q["code_challenge_method"] == "S256"
        code = secrets.token_urlsafe()
        self.codes[code] = (q["code_challenge"], q["nonce"], q["redirect_uri"])
        return RedirectResponse(q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"]}))

    async def token(self, request):
        f = await request.form()
        credentials = base64.b64decode(request.headers["Authorization"].split()[1]).decode()
        challenge, nonce, target = self.codes.pop(f["code"], ("", "", ""))
        check = (
            base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest())
            .decode()
            .rstrip("=")
        )
        if (
            credentials != f"{self.client_id}:{self.client_secret}"
            or check != challenge
            or f["redirect_uri"] != target
        ):
            return JSONResponse({"error": "invalid_grant"}, 400)
        return JSONResponse(
            {
                "access_token": self.sign(),
                "token_type": "Bearer",
                "id_token": self.sign(
                    nonce=nonce, at_hash="x", name=self.name, preferred_username=self.username
                ),
            }
        )
