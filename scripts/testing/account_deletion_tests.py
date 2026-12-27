#!/usr/bin/env python3
"""Test `DELETE /account` on a DEPLOYED stack with two temporary users.

    python scripts/testing/account_deletion_tests.py --output evidence/v1.2/account-deletion.json

User A gets more notes than one page of the deletion (100); user B gets two. Checked: who may
call the route, that A's notes and A's user are gone, that B's notes are unchanged, and what
the access token of A can still do afterwards. Everything created is removed again. No token,
password or address is written to a file.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Attr
from live_api_tests import api, hosted_ui_login, random_password

NOTES_OF_A = 105


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--stack-name", default="serverless-notes-dev")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "eu-north-1"))
    parser.add_argument("--redirect-uri", default="http://localhost:5173/auth/callback")
    parser.add_argument("--output", default="evidence/v1.2/account-deletion.json")
    args = parser.parse_args()
    session = boto3.session.Session(region_name=args.region)
    stack = session.client("cloudformation").describe_stacks(StackName=args.stack_name)["Stacks"][0]
    out = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
    base, domain, pool = out["ApiBaseUrl"], out["CognitoDomain"], out["UserPoolId"]
    cognito = session.client("cognito-idp")
    table = session.resource("dynamodb").Table(out["NotesTableName"])
    results: list[dict] = []

    def check(identifier: str, description: str, actual: object, expected: object) -> None:
        ok = actual == expected
        results.append({"id": identifier, "description": description, "expected": expected,
                        "actual": actual, "status": "PASS" if ok else "FAIL"})
        print(f"[{'PASS' if ok else 'FAIL'}] {identifier} {description}: {actual}")

    def notes_of(subject: str) -> int:
        kwargs = {"FilterExpression": Attr("userId").eq(subject), "ConsistentRead": True}
        count = 0
        while True:
            page = table.scan(**kwargs)
            count += page["Count"]
            if "LastEvaluatedKey" not in page:
                return count
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    suffix = secrets.token_hex(4)
    users = {n: (f"account-test-{n}-{suffix}@example.com", random_password()) for n in "ab"}
    tokens, subjects = {}, {}
    try:
        for name, (email, password) in users.items():
            cognito.admin_create_user(
                UserPoolId=pool, Username=email, MessageAction="SUPPRESS",
                UserAttributes=[{"Name": "email", "Value": email},
                                {"Name": "email_verified", "Value": "true"}])
            cognito.admin_set_user_password(
                UserPoolId=pool, Username=email, Password=password, Permanent=True)
            tokens[name] = hosted_ui_login(domain, out["UserPoolClientId"], args.redirect_uri,
                                           email, password)
            payload = tokens[name]["access_token"].split(".")[1]
            subjects[name] = json.loads(base64.urlsafe_b64decode(payload + "==="))["sub"]
        a, b = tokens["a"]["access_token"], tokens["b"]["access_token"]
        for number in range(NOTES_OF_A):
            status, _ = api(base, "POST", "/notes", a, {"title": f"A{number}", "content": "x"})
            assert status == 201, status
            time.sleep(0.1)  # below the throttle of the method
        for number in range(2):
            assert api(base, "POST", "/notes", b, {"title": f"B{number}", "content": "y"})[0] == 201
        time.sleep(3)  # let the index catch up

        check("K01", "DELETE /account without a token", api(base, "DELETE", "/account")[0], 401)
        read_only = hosted_ui_login(domain, out["ReadOnlyTestClientId"], args.redirect_uri,
                                    *users["a"], "openid notes/read")["access_token"]
        check("K02", "DELETE /account with a read-only token",
              api(base, "DELETE", "/account", read_only)[0] in (401, 403), True)
        check("K03", "notes of A before", notes_of(subjects["a"]), NOTES_OF_A)
        started = time.perf_counter()
        status, body = api(base, "DELETE", "/account", a)
        seconds = round(time.perf_counter() - started, 2)
        check("K04", "DELETE /account of A", status, 200)
        check("K05", "notes reported as deleted", (body or {}).get("data", {}).get("notesDeleted"),
              NOTES_OF_A)
        check("K06", "notes of A in the table afterwards", notes_of(subjects["a"]), 0)
        check("K07", "notes of B unchanged", notes_of(subjects["b"]), 2)
        try:
            cognito.admin_get_user(UserPoolId=pool, Username=subjects["a"])
            gone = False
        except cognito.exceptions.UserNotFoundException:
            gone = True
        check("K08", "user A removed from the pool", gone, True)
        try:
            hosted_ui_login(domain, out["UserPoolClientId"], args.redirect_uri, *users["a"])
            signed_in = True
        except (RuntimeError, urllib.error.HTTPError):
            signed_in = False
        check("K09", "A can sign in again", signed_in, False)
        form = urllib.parse.urlencode({
            "grant_type": "refresh_token", "client_id": out["UserPoolClientId"],
            "refresh_token": tokens["a"]["refresh_token"]}).encode()
        try:
            urllib.request.urlopen(f"{domain}/oauth2/token", data=form, timeout=30)  # noqa: S310
            refreshed = 200
        except urllib.error.HTTPError as error:
            refreshed = error.code
        check("K10", "refresh token of A", refreshed, 400)

        # What the access token issued before the deletion can still do until it expires.
        status, body = api(base, "GET", "/notes", a)
        check("K11", "old access token: GET /notes",
              (status, len((body or {}).get("data", []))) == (200, 0), True)
        status, body = api(base, "DELETE", "/account", a)
        check("K12", "old access token: repeated DELETE /account is safe",
              (status, (body or {}).get("data", {}).get("notesDeleted")) == (200, 0), True)
        status, body = api(base, "POST", "/notes", a, {"title": "after", "content": "z"})
        check("K13", "old access token: POST /notes is still accepted (limitation)", status, 201)
        if status == 201:
            api(base, "DELETE", f"/notes/{body['data']['noteId']}", a)
        check("K14", "nothing of A left after the clean-up", notes_of(subjects["a"]), 0)
    finally:
        for name, (email, _) in users.items():
            token = tokens.get(name, {}).get("access_token")
            if token:
                api(base, "DELETE", "/account", token)
            try:
                cognito.admin_delete_user(UserPoolId=pool, Username=email)
            except cognito.exceptions.UserNotFoundException:
                pass

    failed = sum(r["status"] == "FAIL" for r in results)
    report = {"stack": args.stack_name, "region": args.region,
              "executedAt": datetime.now(UTC).isoformat(timespec="seconds"),
              "notesOfA": NOTES_OF_A, "secondsForDeletion": seconds,
              "passed": len(results) - failed, "failed": failed, "results": results}
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n")
    print(f"{report['passed']} passed, {failed} failed, deletion took {seconds} s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
