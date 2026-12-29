#!/usr/bin/env python3
"""Send test requests to a deployed stack right after a deployment.

    python scripts/deployment/smoke_test.py --stack-name serverless-notes-dev

First every function is invoked directly with an empty event: an import error shows here, and a
working function answers 401. Then a temporary user runs every route once and deletes its own
account. Exit code 1 and a FAILED line mean the deployment is broken.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "testing"))
from live_api_tests import api, hosted_ui_login, random_password

FUNCTIONS = (
    "create-note", "list-notes", "get-note", "update-note", "delete-note", "delete-account",
    "set-user-status",
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stack-name", default="serverless-notes-dev")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "eu-north-1"))
    parser.add_argument("--redirect-uri", default="http://localhost:5173/auth/callback")
    args = parser.parse_args()
    session = boto3.session.Session(region_name=args.region)
    stack = session.client("cloudformation").describe_stacks(StackName=args.stack_name)["Stacks"][0]
    out = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
    lambdas, cognito = session.client("lambda"), session.client("cognito-idp")
    failures: list[str] = []

    def check(name: str, actual: object, expected: object) -> None:
        ok = actual == expected
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {actual}")
        if not ok:
            failures.append(name)

    for function in FUNCTIONS:
        response = lambdas.invoke(FunctionName=f"{args.stack_name}-{function}", Payload=b"{}")
        payload = json.loads(response["Payload"].read())
        status = payload.get("statusCode", response.get("FunctionError"))
        check(f"invoke {function}", status, 401)

    if not failures:
        base, pool = out["ApiBaseUrl"], out["UserPoolId"]
        email, password = f"smoke-{secrets.token_hex(4)}@example.com", random_password()
        cognito.admin_create_user(
            UserPoolId=pool,
            Username=email,
            MessageAction="SUPPRESS",
            UserAttributes=[{"Name": "email", "Value": email},
                            {"Name": "email_verified", "Value": "true"}],
        )
        try:
            cognito.admin_set_user_password(
                UserPoolId=pool, Username=email, Password=password, Permanent=True
            )
            token = hosted_ui_login(out["CognitoDomain"], out["UserPoolClientId"],
                                    args.redirect_uri, email, password)["access_token"]
            check("GET /notes without token", api(base, "GET", "/notes")[0], 401)
            status, body = api(base, "POST", "/notes", token, {"title": "smoke", "content": "test"})
            check("POST /notes", status, 201)
            note = body["data"]["noteId"] if status == 201 else "missing"
            check("GET /notes", api(base, "GET", "/notes", token)[0], 200)
            check("GET /notes/{id}", api(base, "GET", f"/notes/{note}", token)[0], 200)
            update = {"title": "smoke 2", "content": "test"}
            check("PUT /notes/{id}", api(base, "PUT", f"/notes/{note}", token, update)[0], 200)
            check("DELETE /notes/{id}", api(base, "DELETE", f"/notes/{note}", token)[0], 200)
            own = "00000000-0000-4000-8000-000000000000"
            check("PUT /admin/users/{id} as ordinary user",
                  api(base, "PUT", f"/admin/users/{own}", token, {"enabled": False})[0], 403)
            check("DELETE /account", api(base, "DELETE", "/account", token)[0], 200)
        finally:
            try:
                cognito.admin_delete_user(UserPoolId=pool, Username=email)
            except cognito.exceptions.UserNotFoundException:
                pass

    if failures:
        print(f"SMOKE TEST FAILED: {', '.join(failures)}. The deployed stack is broken.")
        return 1
    print("Smoke test passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
