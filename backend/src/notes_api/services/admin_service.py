"""What an administrator may do: enable or disable a user. No access to any note."""

from __future__ import annotations

import re

from notes_api.errors import ForbiddenError, NotFoundError, ServiceUnavailableError
from notes_api.repositories.errors import RepositoryError, UserNotFound
from notes_api.repositories.user_directory import UserDirectory

# In a pool with e-mail sign-in the user name is a UUID. Accepting nothing else also keeps
# e-mail addresses, which Cognito would accept as an alias, out of the path and the logs.
_USER_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class AdminService:
    def __init__(self, directory: UserDirectory) -> None:
        self._directory = directory

    def set_user_enabled(self, admin_id: str, user_id: str, enabled: bool) -> None:
        if _USER_ID.fullmatch(user_id) is None:
            raise NotFoundError("No such user")
        if user_id == admin_id and not enabled:
            raise ForbiddenError("An administrator cannot disable the own account")
        try:
            self._directory.set_enabled(user_id, enabled)
        except UserNotFound:
            raise NotFoundError("No such user") from None
        except RepositoryError as error:
            raise ServiceUnavailableError("The user could not be changed; try again") from error
