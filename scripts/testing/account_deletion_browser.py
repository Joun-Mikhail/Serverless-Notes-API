#!/usr/bin/env python3
"""Delete an account with the button of the hosted web client (temporary user, AWS).

    python scripts/testing/account_deletion_browser.py --frontend frontend

Signs in through the hosted page, opens Settings, cancels once, confirms once and then checks
that the client is signed out and the user and the note are gone.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).parent))
from live_api_tests import api, hosted_ui_login, random_password  # noqa: E402

REGION, STACK = "eu-north-1", "serverless-notes-dev"
SITE = "https://d11c0a7q5fx9qi.cloudfront.net"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--frontend", default=str(Path(__file__).resolve().parents[2] / "frontend"))
    parser.add_argument("--output", default="evidence/v1.2/account-deletion-browser.json")
    args = parser.parse_args()
    cfn = boto3.client("cloudformation", region_name=REGION)
    out = {o["OutputKey"]: o["OutputValue"]
           for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]}
    cognito = boto3.client("cognito-idp", region_name=REGION)
    pool = out["UserPoolId"]
    email, password = f"browser-{secrets.token_hex(4)}@example.com", random_password()
    cognito.admin_create_user(
        UserPoolId=pool, Username=email, MessageAction="SUPPRESS",
        UserAttributes=[{"Name": "email", "Value": email},
                        {"Name": "email_verified", "Value": "true"}])
    token = None
    try:
        cognito.admin_set_user_password(
            UserPoolId=pool, Username=email, Password=password, Permanent=True)
        token = hosted_ui_login(out["CognitoDomain"], out["UserPoolClientId"],
                                "http://localhost:5173/auth/callback", email,
                                password)["access_token"]
        status, _ = api(out["ApiBaseUrl"], "POST", "/notes", token,
                        {"title": "to be deleted", "content": "x"})
        assert status == 201, status
        env = {**os.environ, "SITE": SITE, "EMAIL": email, "PASSWORD": password,
               "FRONTEND": str(Path(args.frontend).resolve())}
        run = subprocess.run(["node", str(Path(__file__).with_suffix(".mjs"))], env=env,
                             timeout=300, capture_output=True, text=True)
        print(run.stdout, run.stderr[-1500:])
        try:
            cognito.admin_get_user(UserPoolId=pool, Username=email)
            user_gone = False
        except cognito.exceptions.UserNotFoundException:
            user_gone = True
        remaining = len(api(out["ApiBaseUrl"], "GET", "/notes", token)[1]["data"])
    finally:
        if token:
            api(out["ApiBaseUrl"], "DELETE", "/account", token)  # also removes the note
        try:
            cognito.admin_delete_user(UserPoolId=pool, Username=email)
        except cognito.exceptions.UserNotFoundException:
            pass
    passed = run.returncode == 0 and user_gone and remaining == 0
    report = {"executedAt": datetime.now(UTC).isoformat(timespec="seconds"), "site": SITE,
              "steps": run.stdout.split("\n")[:-1], "userRemoved": user_gone,
              "notesLeft": remaining, "passed": passed}
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n")
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
