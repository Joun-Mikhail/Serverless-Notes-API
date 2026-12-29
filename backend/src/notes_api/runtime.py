"""Composition root: builds the real dependency graph once per Lambda execution
environment (boto3 clients are expensive to create, so they are reused across
warm invocations)."""

from __future__ import annotations

import os
from collections.abc import Callable
from contextlib import suppress
from functools import lru_cache

import boto3

from notes_api.config import Settings, load_settings
from notes_api.repositories.notes_repository import DynamoNotesRepository
from notes_api.repositories.user_directory import CognitoUserDirectory
from notes_api.services.account_service import AccountService
from notes_api.services.admin_service import AdminService
from notes_api.services.notes_service import NotesService


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


@lru_cache(maxsize=1)
def get_service() -> NotesService:
    settings = get_settings()
    table = boto3.resource("dynamodb").Table(settings.table_name)
    return NotesService(DynamoNotesRepository(table, settings.user_index_name))


@lru_cache(maxsize=1)
def get_account_service() -> AccountService:
    settings = get_settings()
    table = boto3.resource("dynamodb").Table(settings.table_name)
    return AccountService(
        DynamoNotesRepository(table, settings.user_index_name),
        CognitoUserDirectory(boto3.client("cognito-idp"), os.environ["COGNITO_USER_POOL_ID"]),
    )


@lru_cache(maxsize=1)
def get_admin_service() -> AdminService:
    # No table: this function has no access to notes.
    return AdminService(
        CognitoUserDirectory(boto3.client("cognito-idp"), os.environ["COGNITO_USER_POOL_ID"])
    )


def prewarm(build: Callable[[], object] | None = None) -> None:
    """Inside AWS Lambda, build the service while the execution environment initialises.

    Creating the boto3 resource loads botocore's service model. Done lazily it added about
    one second to the first request after every cold start (measured on the deployed stack,
    2026-11-17); during the init phase it happens before any request is waiting. Outside
    Lambda (tests, Local Demo) this does nothing. A failure here is ignored on purpose: the
    first request repeats the work and reports the problem with the normal error envelope.
    """
    if not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return
    with suppress(Exception):  # see docstring: the first request reports the problem
        (build or get_service)()


def cors_allow_origin() -> str:
    return get_settings().cors_allow_origin


def log_level() -> str:
    return get_settings().log_level


def reset() -> None:
    """Forget cached settings and clients (used by tests and the local demo server)."""
    get_settings.cache_clear()
    get_service.cache_clear()
    get_account_service.cache_clear()
    get_admin_service.cache_clear()
