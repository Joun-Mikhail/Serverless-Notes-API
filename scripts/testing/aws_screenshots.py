#!/usr/bin/env python3
"""Screenshots of the deployed web client at 3x scale, with test users that are removed again.

    python scripts/testing/aws_screenshots.py --out evidence/v1.3/screenshots \
        --version 1.3 --commit <commit of the deployed client>

Creates two throw-away users, runs aws_screenshots.mjs (the notes are created through the web
client) and then deletes both accounts with their notes, also after a failure. Needs `npm ci`
and `npx playwright install chromium` in frontend/.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).parent))
from live_api_tests import api, hosted_ui_login, random_password  # noqa: E402

REGION, STACK = "eu-north-1", "serverless-notes-dev"
SITE = "https://d11c0a7q5fx9qi.cloudfront.net"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--out", default="evidence/v1.3/screenshots")
    parser.add_argument("--frontend", default=str(Path(__file__).resolve().parents[2] / "frontend"))
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    cfn = boto3.client("cloudformation", region_name=REGION)
    out = {o["OutputKey"]: o["OutputValue"] for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]}
    cognito = boto3.client("cognito-idp", region_name=REGION)
    users = {"owner": "anna.test@example.com", "other": "second.user@example.com"}
    passwords, created = {}, []
    Path(args.out).mkdir(parents=True, exist_ok=True)
    try:
        for name, email in users.items():
            passwords[name] = random_password()
            cognito.admin_create_user(
                UserPoolId=out["UserPoolId"], Username=email, MessageAction="SUPPRESS",
                UserAttributes=[{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}])
            created.append(name)
            cognito.admin_set_user_password(UserPoolId=out["UserPoolId"], Username=email,
                                            Password=passwords[name], Permanent=True)
        env = {**os.environ, "SITE": SITE, "EMAIL": users["owner"], "PASSWORD": passwords["owner"],
               "OTHER_EMAIL": users["other"], "OTHER_PASSWORD": passwords["other"],
               "OUT": str(Path(args.out).resolve()), "VERSION": args.version, "COMMIT": args.commit,
               "FRONTEND": str(Path(args.frontend).resolve())}
        subprocess.run(["node", str(Path(__file__).with_suffix(".mjs"))], env=env, check=True, timeout=600)
    finally:
        for name in created:  # DELETE /account removes the notes and then the user
            token = hosted_ui_login(out["CognitoDomain"], out["UserPoolClientId"],
                                    "http://localhost:5173/auth/callback", users[name],
                                    passwords[name])["access_token"]
            status, body = api(out["ApiBaseUrl"], "DELETE", "/account", token)
            print("removed", name, status, (body or {}).get("data"))
            if status != 200:
                cognito.admin_delete_user(UserPoolId=out["UserPoolId"], Username=users[name])


if __name__ == "__main__":
    main()
