"""Lambda entry point for `PUT /admin/users/{id}` (SetUserStatus)."""

from notes_api import operations, runtime
from notes_api.http import api_handler

handler = api_handler(
    "SetUserStatus",
    operations.SCOPE_WRITE,
    operations.set_user_status,
    runtime.get_admin_service,
    cors_allow_origin=runtime.cors_allow_origin,
    log_level=runtime.log_level,
)

runtime.prewarm(runtime.get_admin_service)  # boto3 set-up during Lambda init
