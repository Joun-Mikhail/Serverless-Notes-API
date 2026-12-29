"""Account deletion: the caller's notes first, then the Cognito user; safe to repeat."""

from __future__ import annotations

import time
from typing import Any

import boto3
import pytest
from moto import mock_aws

from notes_api import operations
from notes_api.errors import ServiceUnavailableError
from notes_api.http import api_handler
from notes_api.repositories.errors import RepositoryError
from notes_api.repositories.notes_repository import DynamoNotesRepository
from notes_api.repositories.user_directory import CognitoUserDirectory
from notes_api.services.account_service import AccountService
from notes_api.services.notes_service import NotesService
from tests.conftest import ALICE, BOB, ORIGIN, call, make_event


class FakeDirectory:
    def __init__(self, *, fail: bool = False) -> None:
        self.deleted: list[str] = []
        self.fail = fail

    def delete_user(self, username: str) -> None:
        if self.fail:
            raise RepositoryError("InternalErrorException")
        self.deleted.append(username)


class FailsAfter(DynamoNotesRepository):
    """Raises on the delete that follows `ok` successful ones."""

    def __init__(self, table: Any, ok: int) -> None:
        super().__init__(table, "byUser")
        self.ok = ok

    def delete(self, note_id: str, user_id: str) -> None:
        if self.ok == 0:
            raise RepositoryError("ProvisionedThroughputExceededException")
        self.ok -= 1
        super().delete(note_id, user_id)


def add_notes(repository: DynamoNotesRepository, user: str, count: int) -> None:
    service = NotesService(repository)
    for number in range(count):
        service.create_note(user, f"note {number}", "text")


def owners(table: Any) -> list[str]:
    return sorted(item["userId"] for item in table.scan()["Items"])


def test_deletes_every_page_of_notes_and_then_the_user(
    repository: DynamoNotesRepository, table: Any
) -> None:
    add_notes(repository, ALICE, 7)
    add_notes(repository, BOB, 3)
    directory = FakeDirectory()

    deleted = AccountService(repository, directory, page_size=3).delete_account(ALICE)

    assert deleted == 7
    assert owners(table) == [BOB] * 3
    assert directory.deleted == [ALICE]


def test_failure_halfway_keeps_the_user_and_a_repeat_finishes(table: Any) -> None:
    add_notes(DynamoNotesRepository(table, "byUser"), ALICE, 5)
    directory = FakeDirectory()

    with pytest.raises(ServiceUnavailableError):
        AccountService(FailsAfter(table, ok=2), directory, page_size=2).delete_account(ALICE)
    assert owners(table) == [ALICE] * 3
    assert directory.deleted == []

    again = AccountService(DynamoNotesRepository(table, "byUser"), directory, page_size=2)
    assert again.delete_account(ALICE) == 3
    assert owners(table) == []
    assert directory.deleted == [ALICE]


def test_failure_of_the_user_directory_is_reported_and_repeatable(
    repository: DynamoNotesRepository,
) -> None:
    add_notes(repository, ALICE, 1)
    with pytest.raises(ServiceUnavailableError):
        AccountService(repository, FakeDirectory(fail=True)).delete_account(ALICE)
    assert AccountService(repository, FakeDirectory()).delete_account(ALICE) == 0


def test_a_note_already_gone_from_the_table_is_skipped(table: Any) -> None:
    """The index is read with eventual consistency and can still list a deleted note."""

    class Stale(DynamoNotesRepository):
        def delete(self, note_id: str, user_id: str) -> None:
            super().delete(note_id, user_id)
            super().delete(note_id, user_id)  # second time: NoteNotFound

    add_notes(DynamoNotesRepository(table, "byUser"), ALICE, 2)
    assert AccountService(Stale(table, "byUser"), FakeDirectory()).delete_account(ALICE) == 0
    assert owners(table) == []


def test_cognito_directory_deletes_the_user_and_accepts_a_missing_one() -> None:
    with mock_aws():
        client = boto3.client("cognito-idp")
        pool = client.create_user_pool(PoolName="p")["UserPool"]["Id"]
        client.admin_create_user(UserPoolId=pool, Username="u-1")
        directory = CognitoUserDirectory(client, pool)

        directory.delete_user("u-1")
        directory.delete_user("u-1")  # already gone: not an error

        assert client.list_users(UserPoolId=pool)["Users"] == []


def test_cognito_directory_reports_other_errors() -> None:
    with mock_aws():
        directory = CognitoUserDirectory(boto3.client("cognito-idp"), "eu-north-1_missing")
        with pytest.raises(RepositoryError):
            directory.delete_user("u-1")


def account_handler(service: AccountService) -> Any:
    return api_handler(
        "DeleteAccount",
        operations.SCOPE_WRITE,
        operations.delete_account,
        lambda: service,
        cors_allow_origin=lambda: ORIGIN,
    )


def test_handler_deletes_only_the_account_of_the_token(
    repository: DynamoNotesRepository, table: Any
) -> None:
    add_notes(repository, ALICE, 2)
    add_notes(repository, BOB, 1)
    directory = FakeDirectory()
    handler = account_handler(AccountService(repository, directory))
    event = make_event("DELETE", body={"userId": BOB}, query={"userId": BOB})

    status, body = call(handler, event)

    assert (status, body["data"]) == (200, {"deleted": True, "notesDeleted": 2})
    assert owners(table) == [BOB]
    assert directory.deleted == [ALICE]


def test_handler_needs_the_write_scope(repository: DynamoNotesRepository) -> None:
    directory = FakeDirectory()
    claims = {"sub": ALICE, "token_use": "access", "scope": "notes/read"}
    status, _ = call(
        account_handler(AccountService(repository, directory)),
        make_event("DELETE", claims=claims),
    )
    assert status == 403
    assert directory.deleted == []


def _claims(auth_time: object) -> dict[str, Any]:
    claims: dict[str, Any] = {"sub": ALICE, "token_use": "access", "scope": "notes/write"}
    if auth_time is not None:
        claims["auth_time"] = auth_time
    return claims


@pytest.mark.parametrize(
    "auth_time",
    [None, "", "yesterday", -601, -3600],
)
def test_an_old_or_unknown_sign_in_cannot_delete_the_account(
    repository: DynamoNotesRepository, auth_time: object
) -> None:
    if isinstance(auth_time, int):  # seconds relative to now
        auth_time = str(int(time.time()) + auth_time)
    directory = FakeDirectory()
    status, body = call(
        account_handler(AccountService(repository, directory)),
        make_event("DELETE", claims=_claims(auth_time)),
    )
    assert (status, body["error"]["code"]) == (403, "REAUTH_REQUIRED")
    assert directory.deleted == []


def test_a_sign_in_nine_minutes_ago_is_recent_enough(repository: DynamoNotesRepository) -> None:
    directory = FakeDirectory()
    status, _ = call(
        account_handler(AccountService(repository, directory)),
        make_event("DELETE", claims=_claims(str(int(time.time()) - 540))),
    )
    assert status == 200
    assert directory.deleted == [ALICE]
