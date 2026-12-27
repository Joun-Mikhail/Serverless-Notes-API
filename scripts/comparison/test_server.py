"""Token checks of the server variant. Run: PYTHONPATH=backend/src pytest scripts/comparison"""

from __future__ import annotations

import time

import jwt
import pytest
import server
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "https://issuer.example/pool"
CLIENT = "client-1"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(key=KEY, **change):
    claims = {
        "sub": "u1",
        "iss": ISSUER,
        "client_id": CLIENT,
        "token_use": "access",
        "scope": "notes/read notes/write",
        "exp": int(time.time()) + 60,
        **change,
    }
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")


def verify(header: str | None):
    return server.verify(header, lambda _token: KEY.public_key(), ISSUER, CLIENT)


def test_genuine_access_token_is_accepted():
    assert verify("Bearer " + token())["sub"] == "u1"


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "Basic abc",
        "Bearer not-a-jwt",
        "Bearer " + token(key=OTHER),
        "Bearer " + token(exp=int(time.time()) - 10),
        "Bearer " + token(exp=None),
        "Bearer " + token(iss="https://other.example/pool"),
        "Bearer " + token(client_id="another"),
        "Bearer " + token(token_use="id"),
        "Bearer " + jwt.encode({"sub": "u1"}, "s" * 40, algorithm="HS256"),
    ],
)
def test_everything_else_is_refused(header):
    assert verify(header) is None


def test_request_reaches_the_unchanged_handler(monkeypatch):
    import io

    seen = {}

    def handler(event, _context):
        seen.update(event)
        return {"statusCode": 201, "headers": {"Content-Type": "application/json"}, "body": "{}"}

    monkeypatch.setenv("TOKEN_ISSUER", ISSUER)
    monkeypatch.setenv("TOKEN_CLIENT_ID", CLIENT)
    monkeypatch.setattr(server, "_handlers", lambda: {("POST", False): handler})
    monkeypatch.setattr(server, "verify", lambda *a: {"sub": "u1"})
    status = []
    body = server.app(
        {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/notes",
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": "2",
            "wsgi.input": io.BytesIO(b"{}"),
        },
        lambda s, h: status.append(s),
    )
    assert status[0].startswith("201") and b"".join(body) == b"{}"
    assert seen["body"] == "{}" and seen["requestContext"]["authorizer"]["claims"] == {"sub": "u1"}
