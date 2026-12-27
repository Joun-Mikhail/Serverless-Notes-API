"""Lambda entry point for `DELETE /account` (DeleteAccount)."""

from notes_api import operations, runtime
from notes_api.http import api_handler

handler = api_handler(
    "DeleteAccount",
    operations.SCOPE_WRITE,
    operations.delete_account,
    runtime.get_account_service,
    cors_allow_origin=runtime.cors_allow_origin,
    log_level=runtime.log_level,
)

runtime.prewarm(runtime.get_account_service)  # boto3 set-up during Lambda init
