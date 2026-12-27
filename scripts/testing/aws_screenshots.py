#!/usr/bin/env python3
"""Screenshots of the deployed web client at 3x scale, with test users that are removed again.

    python scripts/testing/aws_screenshots.py --out evidence/screenshots

Creates two throw-away users and a few notes through the API, takes the pictures with
aws_screenshots.mjs (needs `npm ci` and `npx playwright install chromium` in frontend/),
and deletes the notes and the users, also after a failure.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).parent))
from live_api_tests import api, hosted_ui_login, random_password  # noqa: E402

REGION, STACK = "eu-north-1", "serverless-notes-dev"
SITE = "https://d11c0a7q5fx9qi.cloudfront.net"
NOTES = [
    ("Reading list", "RFC 7636 (PKCE), RFC 8725 (JWT best practices) and the OWASP API Security Top 10."),
    ("Packing list", "Passport, charger, rain jacket, one notebook and two pens."),
    ("Lab report: Ohm's law", "Measure U and I for five resistors, plot the V-I graph and compare R with the labels."),
    ("Groceries", "Oat milk, coffee, lemons, rice, spinach."),
    ("Questions for the next consultation", "Scope of the evaluation and the format of the attachments."),
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--out", default="evidence/screenshots")
    parser.add_argument("--frontend", default=str(Path(__file__).resolve().parents[2] / "frontend"))
    args = parser.parse_args()
    cfn = boto3.client("cloudformation", region_name=REGION)
    out = {o["OutputKey"]: o["OutputValue"] for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]}
    cognito = boto3.client("cognito-idp", region_name=REGION)
    users = {"owner": "test.user@example.com", "other": "second.user@example.com"}
    passwords, tokens, created, notes = {}, {}, [], []
    try:
        for name, email in users.items():
            passwords[name] = random_password()
            cognito.admin_create_user(
                UserPoolId=out["UserPoolId"], Username=email, MessageAction="SUPPRESS",
                UserAttributes=[{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}])
            created.append(email)
            cognito.admin_set_user_password(UserPoolId=out["UserPoolId"], Username=email,
                                            Password=passwords[name], Permanent=True)
            tokens[name] = hosted_ui_login(out["CognitoDomain"], out["UserPoolClientId"],
                                           "http://localhost:5173/auth/callback", email, passwords[name])["access_token"]
        for owner, title, content in [("owner", t, c) for t, c in NOTES] + [("other", "Private note", "Not yours.")]:
            status, body = api(out["ApiBaseUrl"], "POST", "/notes", tokens[owner], {"title": title, "content": content})
            if status != 201:
                raise RuntimeError(f"seeding failed with HTTP {status}")
            notes.append((owner, body["data"]["noteId"]))
            time.sleep(1.2)
        env = {**os.environ, "SITE": SITE, "EMAIL": users["owner"], "PASSWORD": passwords["owner"],
               "FOREIGN_NOTE": notes[-1][1], "OUT": str(Path(args.out).resolve()),
               # The version conflict needs a second writer: this note is changed through the API.
               "API": out["ApiBaseUrl"], "TOKEN": tokens["owner"], "EDIT_NOTE": notes[1][1],
               "FRONTEND": str(Path(args.frontend).resolve())}
        subprocess.run(["node", str(Path(__file__).with_suffix(".mjs"))], env=env, check=True, timeout=300)
    finally:
        for owner, note in notes:
            api(out["ApiBaseUrl"], "DELETE", f"/notes/{note}", tokens[owner])
            time.sleep(1.2)
        for email in created:
            cognito.admin_delete_user(UserPoolId=out["UserPoolId"], Username=email)
    print("test notes and users removed")


if __name__ == "__main__":
    main()
