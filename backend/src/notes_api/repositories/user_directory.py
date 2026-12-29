"""Access to the user directory. The only module that talks to Amazon Cognito."""

from __future__ import annotations

from typing import Any, Protocol

from botocore.exceptions import BotoCoreError, ClientError

from notes_api.repositories.errors import RepositoryError, UserNotFound


class UserDirectory(Protocol):
    def delete_user(self, username: str) -> None: ...

    def set_enabled(self, username: str, enabled: bool) -> None: ...


class CognitoUserDirectory:
    def __init__(self, client: Any, user_pool_id: str) -> None:
        """`client` is a boto3 cognito-idp client."""
        self._client = client
        self._user_pool_id = user_pool_id

    def delete_user(self, username: str) -> None:
        """Delete the user. A user who is already gone is not an error (safe to repeat)."""
        try:
            self._client.admin_delete_user(UserPoolId=self._user_pool_id, Username=username)
        except ClientError as error:
            code = str(error.response.get("Error", {}).get("Code", "Unknown"))
            if code != "UserNotFoundException":
                raise RepositoryError(code) from error
        except BotoCoreError as error:
            raise RepositoryError(type(error).__name__) from error

    def set_enabled(self, username: str, enabled: bool) -> None:
        """Enable or disable the sign-in of a user."""
        change = self._client.admin_enable_user if enabled else self._client.admin_disable_user
        try:
            change(UserPoolId=self._user_pool_id, Username=username)
        except ClientError as error:
            code = str(error.response.get("Error", {}).get("Code", "Unknown"))
            if code == "UserNotFoundException":
                raise UserNotFound from error
            raise RepositoryError(code) from error
        except BotoCoreError as error:
            raise RepositoryError(type(error).__name__) from error
