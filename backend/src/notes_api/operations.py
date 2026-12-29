"""The seven operations of the API as pure functions: (Request, NotesService) -> Result.

They contain no AWS or HTTP-envelope code, which keeps them trivial to unit test.
"""

from __future__ import annotations

import time

from notes_api.errors import ForbiddenError, ReauthRequiredError, ValidationError
from notes_api.http import Request, Result
from notes_api.pagination import decode_cursor, encode_cursor
from notes_api.services.account_service import AccountService
from notes_api.services.admin_service import AdminService
from notes_api.services.notes_service import NotesService
from notes_api.validation.notes import (
    parse_json_object,
    validate_note_id,
    validate_note_input,
    validate_page_size,
)

SCOPE_READ = "notes/read"
SCOPE_WRITE = "notes/write"
ADMIN_GROUP = "admin"
MAX_SIGN_IN_AGE_SECONDS = 600


def create_note(request: Request, service: NotesService) -> Result:
    data = validate_note_input(parse_json_object(request.body), allow_version=False)
    note = service.create_note(request.user_id, data.title, data.content)
    return Result(201, note.to_api())


def list_notes(request: Request, service: NotesService) -> Result:
    unknown = sorted(set(request.query_parameters) - {"limit", "nextToken"})
    if unknown:
        raise ValidationError(
            f"Unknown query parameter: {unknown[0]}",
            [{"field": name, "issue": "unknown query parameter"} for name in unknown],
        )
    limit = validate_page_size(request.query_parameters.get("limit"))
    token = request.query_parameters.get("nextToken")
    cursor = decode_cursor(token) if token is not None else None
    page = service.list_notes(request.user_id, limit, cursor)
    return Result(
        200,
        [note.to_api() for note in page.notes],
        meta={
            "count": len(page.notes),
            "limit": limit,
            "nextToken": encode_cursor(page.next_cursor) if page.next_cursor else None,
        },
    )


def get_note(request: Request, service: NotesService) -> Result:
    note_id = validate_note_id(request.path_parameters.get("id"))
    return Result(200, service.get_note(request.user_id, note_id).to_api())


def update_note(request: Request, service: NotesService) -> Result:
    note_id = validate_note_id(request.path_parameters.get("id"))
    data = validate_note_input(parse_json_object(request.body), allow_version=True)
    note = service.update_note(
        request.user_id, note_id, data.title, data.content, data.expected_version
    )
    return Result(200, note.to_api())


def delete_note(request: Request, service: NotesService) -> Result:
    note_id = validate_note_id(request.path_parameters.get("id"))
    service.delete_note(request.user_id, note_id)
    return Result(200, {"noteId": note_id, "deleted": True})


def delete_account(request: Request, service: AccountService) -> Result:
    # Path, query and body are ignored: only the account of the token can be deleted.
    # A stolen or forgotten session must not be enough for this.
    if request.auth_time is None or time.time() - request.auth_time > MAX_SIGN_IN_AGE_SECONDS:
        raise ReauthRequiredError("Sign in again to delete the account")
    return Result(200, {"deleted": True, "notesDeleted": service.delete_account(request.user_id)})


def set_user_status(request: Request, service: AdminService) -> Result:
    if ADMIN_GROUP not in request.groups:
        raise ForbiddenError("Only an administrator may do this")
    body = parse_json_object(request.body)
    enabled = body.get("enabled")
    if set(body) != {"enabled"} or not isinstance(enabled, bool):
        raise ValidationError('The body must be {"enabled": true} or {"enabled": false}')
    user_id = str(request.path_parameters.get("id", ""))
    service.set_user_enabled(request.user_id, user_id, enabled)
    return Result(200, {"userId": user_id, "enabled": enabled})
