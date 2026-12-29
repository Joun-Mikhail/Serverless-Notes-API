#!/usr/bin/env python3
"""Live checks of version 1.3: administrator role, recent sign-in for account deletion, and
the use of access tokens after disabling and signing out.

    python scripts/testing/v13_live_tests.py --output evidence/v1.3/admin-reauth-signout.json

Takes about 11 minutes. Creates temporary users (and one temporary group) and removes them.
"""

from __future__ import annotations

import argparse
import base64
import json
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import boto3
from live_api_tests import api_full, hosted_ui_login, random_password

REGION, STACK = "eu-north-1", "serverless-notes-dev"
REDIRECT = "http://localhost:5173/auth/callback"
TEMP_GROUP = "thesis-temp-group"
UNKNOWN = "99999999-9999-4999-8999-999999999999"


def claims_of(token: str) -> dict[str, Any]:
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    cfn = boto3.client("cloudformation", region_name=REGION)
    cognito = boto3.client("cognito-idp", region_name=REGION)
    gateway = boto3.client("apigateway", region_name=REGION)
    out = {o["OutputKey"]: o["OutputValue"]
           for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]}
    base, pool, client = out["ApiBaseUrl"], out["UserPoolId"], out["UserPoolClientId"]
    api_id = cfn.describe_stack_resource(StackName=STACK, LogicalResourceId="NotesApi")[
        "StackResourceDetail"]["PhysicalResourceId"]
    authorizer = gateway.get_authorizers(restApiId=api_id)["items"][0]

    results: list[dict[str, Any]] = []
    observed: dict[str, Any] = {
        "authorizerResultTtlInSeconds": authorizer.get("authorizerResultTtlInSeconds"),
    }

    def check(identifier: str, description: str, actual: Any, expected: Any) -> None:
        status = "PASS" if actual == expected else "FAIL"
        results.append({"id": identifier, "description": description, "expected": expected,
                        "actual": actual, "status": status})
        print(f"[{status}] {identifier} {description}: {actual}", flush=True)

    def call(method: str, path: str, token: str, body: Any = None) -> tuple[int, str | None, Any]:
        for attempt in range(6):
            status, payload, _ = api_full(base, method, path, token, body)
            if status != 429:
                break
            time.sleep(1 + attempt)
        code = (payload or {}).get("error", {}).get("code")
        return status, code, (payload or {}).get("data")

    users: dict[str, dict[str, str]] = {}

    def create(name: str, group: str | None = None) -> dict[str, str]:
        email = f"v13-{name}-{secrets.token_hex(4)}@example.com"
        password = random_password()
        user = cognito.admin_create_user(
            UserPoolId=pool, Username=email, MessageAction="SUPPRESS",
            UserAttributes=[{"Name": "email", "Value": email},
                            {"Name": "email_verified", "Value": "true"}])["User"]
        cognito.admin_set_user_password(UserPoolId=pool, Username=email, Password=password,
                                        Permanent=True)
        if group:
            cognito.admin_add_user_to_group(UserPoolId=pool, Username=email, GroupName=group)
        users[name] = {"email": email, "password": password, "id": user["Username"]}
        return users[name]

    def login(name: str) -> dict[str, str]:
        return hosted_ui_login(out["CognitoDomain"], client, REDIRECT,
                               users[name]["email"], users[name]["password"])

    def token_request(form: dict[str, str]) -> tuple[int, dict[str, Any]]:
        try:
            with urllib.request.urlopen(  # noqa: S310
                f"{out['CognitoDomain']}/oauth2/token",
                data=urllib.parse.urlencode(form).encode(), timeout=30) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def refresh(tokens: dict[str, str]) -> tuple[int, dict[str, Any]]:
        return token_request({"grant_type": "refresh_token", "client_id": client,
                              "refresh_token": tokens["refresh_token"]})

    temp_group = False
    try:
        for name in ("old", "other", "leaver"):
            create(name)
        create("admin", "admin")

        # The sign-in that will be too old at the end.
        old = login("old")
        old_started = time.time()
        check("R00", "note of the user with the old sign-in",
              call("POST", "/notes", old["access_token"], {"title": "old", "content": "x"})[0], 201)

        admin = login("admin")["access_token"]
        other = login("other")
        other_token = other["access_token"]
        note = call("POST", "/notes", other_token, {"title": "private", "content": "x"})[2]["noteId"]

        # --- How API Gateway passes the group claim -------------------------------------
        def authorizer_claim(token: str) -> Any:
            answer = gateway.test_invoke_authorizer(
                restApiId=api_id, authorizerId=authorizer["id"],
                headers={"Authorization": token})
            return (answer.get("claims") or {}).get("cognito:groups")  # needs an ID token

        observed["cognitoGroupsOneGroup"] = authorizer_claim(login("admin")["id_token"])
        cognito.create_group(UserPoolId=pool, GroupName=TEMP_GROUP)
        temp_group = True
        cognito.admin_add_user_to_group(UserPoolId=pool, Username=users["admin"]["email"],
                                        GroupName=TEMP_GROUP)
        observed["cognitoGroupsTwoGroups"] = authorizer_claim(login("admin")["id_token"])
        print("observed", observed, flush=True)

        # --- Administrator role ----------------------------------------------------------
        path = f"/admin/users/{users['other']['id']}"
        check("M01", "ordinary user cannot disable another",
              call("PUT", f"/admin/users/{users['admin']['id']}", other_token,
                   {"enabled": False})[:2], (403, "FORBIDDEN"))
        check("M02", "administrator cannot read a note of another user",
              call("GET", f"/notes/{note}", admin)[:2], (403, "FORBIDDEN"))
        check("M03", "unknown user",
              call("PUT", f"/admin/users/{UNKNOWN}", admin, {"enabled": False})[:2],
              (404, "NOT_FOUND"))
        check("M04", "administrator cannot disable the own account",
              call("PUT", f"/admin/users/{users['admin']['id']}", admin, {"enabled": False})[:2],
              (403, "FORBIDDEN"))
        check("M05", "wrong body", call("PUT", path, admin, {"enabled": "no"})[:2],
              (400, "VALIDATION_ERROR"))
        check("M06", "administrator disables a user",
              call("PUT", path, admin, {"enabled": False})[0], 200)
        check("M07", "user is disabled in the pool", cognito.admin_get_user(
            UserPoolId=pool, Username=users["other"]["email"])["Enabled"], False)
        check("M08", "disabled user keeps access with the issued token (limitation)",
              call("GET", f"/notes/{note}", other_token)[0], 200)
        check("M09", "disabled user gets no new token with the refresh token",
              refresh(other)[0], 400)
        try:
            login("other")
            signed_in = True
        except RuntimeError:
            signed_in = False
        check("M10", "disabled user cannot sign in", signed_in, False)
        check("M11", "administrator enables the user again",
              call("PUT", path, admin, {"enabled": True})[0], 200)
        login("other")
        check("M12", "enabled user can sign in again", True, True)

        # --- Access token after a global sign-out ----------------------------------------
        leaver = login("leaver")
        token = leaver["access_token"]
        check("S00", "before the sign-out", call("GET", "/notes", token)[0], 200)
        cognito.admin_user_global_sign_out(UserPoolId=pool, Username=users["leaver"]["email"])
        signed_out = time.time()
        after: dict[str, int] = {}
        for delay in (0, 30, 60, 300, 330, 600):
            time.sleep(max(0.0, signed_out + delay - time.time()))
            after[f"{delay}s"] = call("GET", "/notes", token)[0]
            print(f"  {delay} s after sign-out: {after[f'{delay}s']}", flush=True)
        observed["accessTokenAfterSignOut"] = after
        check("S01", "access token still accepted 600 s after the sign-out (limitation)",
              after["600s"], 200)
        check("S02", "refresh token refused after the sign-out", refresh(leaver)[0], 400)

        # --- Account deletion needs a recent sign-in -------------------------------------
        time.sleep(max(0.0, old_started + 630 - time.time()))
        age = int(time.time()) - int(claims_of(old["access_token"])["auth_time"])
        observed["ageOfOldSignInSeconds"] = age
        check("R01", "DELETE /account with a sign-in older than 10 minutes",
              call("DELETE", "/account", old["access_token"])[:2], (403, "REAUTH_REQUIRED"))
        status, refreshed = refresh(old)
        check("R02", "a refreshed token keeps the old sign-in time",
              (status, claims_of(refreshed["access_token"])["auth_time"]),
              (200, claims_of(old["access_token"])["auth_time"]))
        check("R03", "DELETE /account with the refreshed token",
              call("DELETE", "/account", refreshed["access_token"])[:2], (403, "REAUTH_REQUIRED"))
        check("R04", "nothing was deleted",
              len(call("GET", "/notes", old["access_token"])[2]), 1)
        status, _, data = call("DELETE", "/account", login("old")["access_token"])
        check("R05", "DELETE /account after a new sign-in", (status, data["notesDeleted"]), (200, 1))
    finally:
        for name, user in users.items():
            try:
                if name == "other":
                    cognito.admin_enable_user(UserPoolId=pool, Username=user["email"])
                    token = login(name)["access_token"]
                    for item in call("GET", "/notes", token)[2] or []:
                        call("DELETE", f"/notes/{item['noteId']}", token)
                cognito.admin_delete_user(UserPoolId=pool, Username=user["email"])
            except cognito.exceptions.UserNotFoundException:
                pass
        if temp_group:
            cognito.delete_group(UserPoolId=pool, GroupName=TEMP_GROUP)

    failed = sum(r["status"] == "FAIL" for r in results)
    report = {"executedAt": datetime.now(UTC).isoformat(timespec="seconds"),
              "passed": len(results) - failed, "failed": failed, "observed": observed,
              "results": results}
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n")
    print(f"{report['passed']} passed, {failed} failed -> {args.output}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
