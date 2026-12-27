"""The same five Lambda handlers behind a small HTTPS server (for the comparison only).

gunicorn serves this WSGI application in a container. It does, in the process, what API
Gateway and its Cognito authorizer do in front of the functions: it verifies the access
token (RS256 signature from the pool's key set, issuer, expiry, app client, token_use) and
then calls the unchanged handler with a REST proxy event. It has no throttling, no CORS and
no gateway request limits.

Settings: NOTES_TABLE_NAME, NOTES_USER_INDEX_NAME, CORS_ALLOW_ORIGIN, TOKEN_ISSUER,
TOKEN_CLIENT_ID.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable, Iterable
from functools import lru_cache
from typing import Any
from urllib.parse import parse_qsl

import jwt

_NOTE_PATH = re.compile(r"^/notes/([^/]+)$")
_MAX_BODY = 1024 * 1024


def verify(
    authorization: str | None, key_for: Callable[[str], Any], issuer: str, client_id: str
) -> dict[str, Any] | None:
    """Claims of a valid Cognito access token sent as `Bearer <token>`, otherwise None."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme != "Bearer" or not token:
        return None
    try:
        claims = jwt.decode(
            token,
            key_for(token),
            algorithms=["RS256"],
            issuer=issuer,
            options={"require": ["exp", "iss", "sub"]},
        )
    except jwt.PyJWTError:
        return None
    if claims.get("client_id") != client_id or claims.get("token_use") != "access":
        return None
    return claims


@lru_cache(maxsize=1)
def _key_set() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(os.environ["TOKEN_ISSUER"] + "/.well-known/jwks.json", lifespan=3600)


@lru_cache(maxsize=1)
def _handlers() -> dict[tuple[str, bool], Callable[[dict[str, Any], Any], dict[str, Any]]]:
    from notes_api.handlers import create_note, delete_note, get_note, list_notes, update_note

    return {
        ("POST", False): create_note.handler,
        ("GET", False): list_notes.handler,
        ("GET", True): get_note.handler,
        ("PUT", True): update_note.handler,
        ("DELETE", True): delete_note.handler,
    }


def _reply(start_response: Callable[..., Any], status: int, body: str, headers: dict[str, str]) -> list[bytes]:
    data = body.encode()
    start_response(f"{status} .", [*headers.items(), ("Content-Length", str(len(data)))])
    return [data]


def _error(start_response: Callable[..., Any], status: int, code: str) -> list[bytes]:
    body = json.dumps({"error": {"code": code}})
    return _reply(start_response, status, body, {"Content-Type": "application/json"})


def app(environ: dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
    method, path = environ["REQUEST_METHOD"], environ.get("PATH_INFO", "")
    note = _NOTE_PATH.match(path)
    handler = _handlers().get((method, bool(note)))
    length = int(environ.get("CONTENT_LENGTH") or 0)
    if length > _MAX_BODY:
        return _error(start_response, 413, "PAYLOAD_TOO_LARGE")
    # Read the body before any reply, so that a kept-alive connection stays usable.
    raw = environ["wsgi.input"].read(length) if length else b""
    if handler is None or (path != "/notes" and not note):
        return _error(start_response, 404, "NOT_FOUND")
    claims = verify(
        environ.get("HTTP_AUTHORIZATION"),
        lambda token: _key_set().get_signing_key_from_jwt(token).key,
        os.environ["TOKEN_ISSUER"],
        os.environ["TOKEN_CLIENT_ID"],
    )
    if claims is None:
        return _error(start_response, 401, "UNAUTHORIZED")
    content_type = environ.get("CONTENT_TYPE")
    event = {
        "httpMethod": method,
        "path": path,
        "headers": {"Content-Type": content_type} if content_type else {},
        "pathParameters": {"id": note.group(1)} if note else None,
        "queryStringParameters": dict(parse_qsl(environ.get("QUERY_STRING", ""), keep_blank_values=True)) or None,
        "body": raw.decode("utf-8", errors="replace") if length else None,
        "isBase64Encoded": False,
        "requestContext": {"requestId": str(uuid.uuid4()), "authorizer": {"claims": claims}},
    }
    response = handler(event, None)
    return _reply(start_response, response["statusCode"], response["body"], response["headers"])
