"""Deletion of an account: first the caller's notes, then the user.

The order matters. If anything fails, the user still exists, can sign in and can repeat the
request, which continues where the last one stopped.
"""

from __future__ import annotations

from notes_api.errors import ServiceUnavailableError
from notes_api.models.note import PageCursor
from notes_api.repositories.errors import NoteNotFound, RepositoryError
from notes_api.repositories.notes_repository import NotesRepository
from notes_api.repositories.user_directory import UserDirectory

_UNFINISHED = "The account was not deleted completely; please repeat the request"


class AccountService:
    def __init__(
        self, repository: NotesRepository, directory: UserDirectory, page_size: int = 100
    ) -> None:
        self._repository = repository
        self._directory = directory
        self._page_size = page_size

    def delete_account(self, user_id: str) -> int:
        """Delete all notes of `user_id` and then the user. Returns the notes deleted now."""
        deleted = 0
        cursor: PageCursor | None = None
        try:
            while True:
                page = self._repository.list_for_user(user_id, self._page_size, cursor)
                for note in page.notes:
                    try:
                        self._repository.delete(note.note_id, user_id)
                    except NoteNotFound:
                        continue  # the index can lag behind the table
                    deleted += 1
                cursor = page.next_cursor
                if cursor is None:
                    break
            # In a Cognito pool with e-mail sign-in the user name is the `sub`.
            self._directory.delete_user(user_id)
        except RepositoryError as error:
            raise ServiceUnavailableError(_UNFINISHED) from error
        return deleted
