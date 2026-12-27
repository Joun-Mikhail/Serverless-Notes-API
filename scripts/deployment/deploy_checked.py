#!/usr/bin/env python3
"""Deploy the backend through a reviewed change set, with checks before and after.

    python scripts/deployment/deploy_checked.py plan [--set Name=Value ...]
    python scripts/deployment/deploy_checked.py execute --change-set NAME

`plan` builds the package from backend/src, checks it (check_package.py), uploads it and only
then creates a change set and prints it. It refuses a change set that would remove or replace
the table or the user pool. Parameters that are not set keep their values.
`execute` runs the reviewed change set and then the smoke test. The SAM CLI is not needed.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import boto3
from check_package import build_package, check_package

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "infrastructure" / "template.yaml"
PROTECTED = ("AWS::DynamoDB::Table", "AWS::Cognito::UserPool")


def dangerous(changes: list[dict]) -> list[str]:
    """Changes that would lose the notes or the user accounts."""
    return [
        f"{c['Action']} {c['LogicalResourceId']} (replacement: {c.get('Replacement')})"
        for c in changes
        if c["ResourceType"] in PROTECTED
        and (c["Action"] == "Remove" or c.get("Replacement") in ("True", "Conditional"))
    ]


def plan(args: argparse.Namespace, session: boto3.session.Session) -> int:
    package = build_package(ROOT / "backend" / "src", ROOT / "build" / "function.zip")
    problems = check_package(package, TEMPLATE, ROOT / "backend" / "src")
    if problems:
        print("\n".join(problems))
        print("Package check FAILED. No change set was created.")
        return 1
    print("Package check passed.")

    cfn, s3 = session.client("cloudformation"), session.client("s3")
    managed = cfn.describe_stacks(StackName="aws-sam-cli-managed-default")["Stacks"][0]
    bucket = next(o["OutputValue"] for o in managed["Outputs"] if o["OutputKey"] == "SourceBucket")
    key = f"{args.stack_name}/{hashlib.sha256(package.read_bytes()).hexdigest()}.zip"
    s3.upload_file(str(package), bucket, key)
    text, count = re.subn(
        r"(?m)^    CodeUri: \.\./backend/src/$", f"    CodeUri: s3://{bucket}/{key}",
        TEMPLATE.read_text(encoding="utf-8"),
    )
    assert count == 1, "Globals CodeUri not found in the template"
    s3.put_object(Bucket=bucket, Key=f"{args.stack_name}/template.yaml", Body=text.encode())

    values = dict(item.split("=", 1) for item in args.set)
    current = cfn.describe_stacks(StackName=args.stack_name)["Stacks"][0]["Parameters"]
    parameters = [
        {"ParameterKey": p["ParameterKey"], "ParameterValue": values.pop(p["ParameterKey"])}
        if p["ParameterKey"] in values
        else {"ParameterKey": p["ParameterKey"], "UsePreviousValue": True}
        for p in current
    ] + [{"ParameterKey": k, "ParameterValue": v} for k, v in values.items()]
    name = f"checked-{int(time.time())}"
    cfn.create_change_set(
        StackName=args.stack_name,
        ChangeSetName=name,
        TemplateURL=f"https://{bucket}.s3.{session.region_name}.amazonaws.com/"
        f"{args.stack_name}/template.yaml",
        Parameters=parameters,
        Capabilities=["CAPABILITY_IAM", "CAPABILITY_AUTO_EXPAND"],
    )
    while True:
        described = cfn.describe_change_set(StackName=args.stack_name, ChangeSetName=name)
        if described["Status"] in ("CREATE_COMPLETE", "FAILED"):
            break
        time.sleep(3)
    if described["Status"] == "FAILED":
        print("Change set failed:", described.get("StatusReason"))
        return 1
    changes = [c["ResourceChange"] for c in described["Changes"]]
    for c in changes:
        print(f"{c['Action']:<7} {c.get('Replacement', '-'):<11} {c['ResourceType']:<40} "
              f"{c['LogicalResourceId']}")
    if dangerous(changes):
        cfn.delete_change_set(StackName=args.stack_name, ChangeSetName=name)
        print("REFUSED, change set deleted:", "; ".join(dangerous(changes)))
        return 1
    print(f"Review the list, then: deploy_checked.py execute --change-set {name}")
    return 0


def execute(args: argparse.Namespace, session: boto3.session.Session) -> int:
    cfn = session.client("cloudformation")
    cfn.execute_change_set(StackName=args.stack_name, ChangeSetName=args.change_set)
    cfn.get_waiter("stack_update_complete").wait(
        StackName=args.stack_name, WaiterConfig={"Delay": 5}
    )
    print("Stack update complete. Sending test requests.")
    smoke = Path(__file__).with_name("smoke_test.py")
    return subprocess.call(  # noqa: S603
        [sys.executable, str(smoke), "--stack-name", args.stack_name,
         "--region", session.region_name]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("command", choices=("plan", "execute"))
    parser.add_argument("--stack-name", default="serverless-notes-dev")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "eu-north-1"))
    parser.add_argument("--set", action="append", default=[], metavar="Name=Value")
    parser.add_argument("--change-set")
    args = parser.parse_args()
    session = boto3.session.Session(region_name=args.region)
    return {"plan": plan, "execute": execute}[args.command](args, session)


if __name__ == "__main__":
    sys.exit(main())
