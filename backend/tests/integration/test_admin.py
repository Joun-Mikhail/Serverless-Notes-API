"""PUT /admin/users/{id}: only members of the group `admin` may enable or disable users."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from moto import mock_aws

from notes_api import operations
from notes_api.http import api_handler
from notes_api.repositories.user_directory import CognitoUserDirectory
from notes_api.security.identity import get_groups
from notes_api.services.admin_service import AdminService
from tests.conftest import ALL_SCOPES, ORIGIN, call, make_event

ADMIN = "11111111-1111-4111-8111-111111111111"
UNKNOWN = "99999999-9999-4999-8999-999999999999"


@pytest.fixture
def pool() -> Iterator[tuple[Any, str, str]]:
    """A user pool with one ordinary user; returns (client, pool id, that user's sub)."""
    with mock_aws():
        cognito = boto3.client("cognito-idp")
        pool_id = cognito.create_user_pool(PoolName="p", UsernameAttributes=["email"])["UserPool"][
            "Id"
        ]
        user = cognito.admin_create_user(UserPoolId=pool_id, Username="someone@example.com")["User"]
        yield cognito, pool_id, user["Username"]


def handler(pool: tuple[Any, str, str]) -> Any:
    service = AdminService(CognitoUserDirectory(pool[0], pool[1]))
    return api_handler(
        "SetUserStatus",
        operations.SCOPE_WRITE,
        operations.set_user_status,
        lambda: service,
        cors_allow_origin=lambda: ORIGIN,
    )


def request(
    target: str, body: Any, *, caller: str = ADMIN, groups: str | None = "admin"
) -> dict[str, Any]:
    claims = {"sub": caller, "token_use": "access", "scope": ALL_SCOPES}
    if groups is not None:
        claims["cognito:groups"] = groups
    return make_event("PUT", note_id=target, body=body, claims=claims)


def enabled(pool: tuple[Any, str, str]) -> bool:
    return bool(pool[0].admin_get_user(UserPoolId=pool[1], Username=pool[2])["Enabled"])


def test_an_administrator_disables_and_enables_a_user(pool: tuple[Any, str, str]) -> None:
    status, body = call(handler(pool), request(pool[2], {"enabled": False}))
    assert (status, body["data"]) == (200, {"userId": pool[2], "enabled": False})
    assert enabled(pool) is False
    status, _ = call(handler(pool), request(pool[2], {"enabled": True}))
    assert status == 200
    assert enabled(pool) is True


@pytest.mark.parametrize("groups", [None, "", "users", "administrators", "not-admin"])
def test_others_get_403(pool: tuple[Any, str, str], groups: str | None) -> None:
    status, body = call(handler(pool), request(pool[2], {"enabled": False}, groups=groups))
    assert (status, body["error"]["code"]) == (403, "FORBIDDEN")
    assert enabled(pool) is True


def test_others_get_403_before_the_request_is_looked_at(pool: tuple[Any, str, str]) -> None:
    status, _ = call(handler(pool), request(UNKNOWN, {"enabled": "maybe"}, groups=None))
    assert status == 403


@pytest.mark.parametrize("target", [UNKNOWN, "someone@example.com", "not-a-uuid"])
def test_an_unknown_user_is_404(pool: tuple[Any, str, str], target: str) -> None:
    status, body = call(handler(pool), request(target, {"enabled": False}))
    assert (status, body["error"]["code"]) == (404, "NOT_FOUND")


def test_an_administrator_cannot_disable_the_own_account(pool: tuple[Any, str, str]) -> None:
    status, _ = call(handler(pool), request(pool[2], {"enabled": False}, caller=pool[2]))
    assert status == 403
    assert enabled(pool) is True


@pytest.mark.parametrize(
    "body",
    [None, {}, {"enabled": "false"}, {"enabled": 0}, {"enabled": False, "x": 1}, [False], "{"],
)
def test_the_body_must_be_exactly_one_boolean(pool: tuple[Any, str, str], body: Any) -> None:
    status, _ = call(handler(pool), request(pool[2], body))
    assert status == 400
    assert enabled(pool) is True


def test_a_failure_of_cognito_is_503(pool: tuple[Any, str, str]) -> None:
    broken = AdminService(CognitoUserDirectory(pool[0], "eu-north-1_missing"))
    failing = api_handler(
        "SetUserStatus",
        operations.SCOPE_WRITE,
        operations.set_user_status,
        lambda: broken,
        cors_allow_origin=lambda: ORIGIN,
    )
    status, body = call(failing, request(pool[2], {"enabled": False}))
    assert (status, body["error"]["code"]) == (503, "SERVICE_UNAVAILABLE")


@pytest.mark.parametrize(
    "raw", ["admin", "other,admin", "admin, other", "[admin other]", "[admin]", ["admin"]]
)
def test_the_group_claim_is_read_in_all_its_forms(raw: Any) -> None:
    event = {"requestContext": {"authorizer": {"claims": {"cognito:groups": raw}}}}
    assert "admin" in get_groups(event)


def test_a_401_from_a_function_names_the_bearer_scheme(pool: tuple[Any, str, str]) -> None:
    response = handler(pool)(make_event("PUT", user=None, body={"enabled": True}), None)
    assert response["statusCode"] == 401
    assert response["headers"]["WWW-Authenticate"] == "Bearer"
    assert json.loads(response["body"])["error"]["code"] == "UNAUTHORIZED"
