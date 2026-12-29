#!/usr/bin/env python3
"""Temporary AWS resources of campaign C (server comparison and load test from the region).

    python scripts/comparison/aws_setup.py up       # table, role, security group, two instances
    python scripts/comparison/aws_setup.py status   # instances and finished runs
    python scripts/comparison/aws_setup.py fetch    # copy the results into evidence/
    python scripts/comparison/aws_setup.py down     # delete everything tagged thesis-temp

Everything carries the tag thesis-temp; `down` removes only what carries it. The instances
terminate when they shut down, which they do by themselves after 170 minutes at the latest.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).parent))

REGION, STACK, TAG = "eu-north-1", "serverless-notes-dev", "thesis-temp"
TABLE, ROLE, GROUP = f"{TAG}-notes", f"{TAG}-role", f"{TAG}-sg"
# Both types are among those the account's free plan allows to launch.
TYPES = {"loadgen": "c7i-flex.large", "server": "t4g.small"}
ARCHITECTURE = {"loadgen": "x86_64", "server": "arm64"}
TAGS = [{"Key": TAG, "Value": "true"}]
ROOT = Path(__file__).resolve().parents[2]
CAMPAIGN = os.environ.get("CAMPAIGN", "c")
OUT = ROOT / "evidence" / {"c": "campaign-c-2026-12-27", "d": "campaign-d-2026-12-28",
                           "e": "campaign-e-2026-12-29"}[CAMPAIGN]

ec2 = boto3.client("ec2", region_name=REGION)
iam = boto3.client("iam")
db = boto3.client("dynamodb", region_name=REGION)


def stack() -> tuple[dict[str, str], str]:
    cfn = boto3.client("cloudformation", region_name=REGION)
    outputs = {o["OutputKey"]: o["OutputValue"] for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]}
    api = cfn.describe_stack_resource(StackName=STACK, LogicalResourceId="NotesApi")
    return outputs, api["StackResourceDetail"]["PhysicalResourceId"]


def create_table() -> str:
    db.create_table(
        TableName=TABLE, BillingMode="PAY_PER_REQUEST", Tags=TAGS,
        AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("noteId", "userId", "userSortKey")],
        KeySchema=[{"AttributeName": "noteId", "KeyType": "HASH"}],
        GlobalSecondaryIndexes=[{
            "IndexName": "byUser",
            "KeySchema": [{"AttributeName": "userId", "KeyType": "HASH"},
                          {"AttributeName": "userSortKey", "KeyType": "RANGE"}],
            "Projection": {"ProjectionType": "ALL"}}])
    db.get_waiter("table_exists").wait(TableName=TABLE)
    return str(db.describe_table(TableName=TABLE)["Table"]["TableArn"])


def create_role(table_arn: str, api_id: str, pool_id: str) -> None:
    account = boto3.client("sts").get_caller_identity()["Account"]
    trust = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
    policy = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow",
         "Action": ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem",
                    "dynamodb:Query"],
         "Resource": [table_arn, f"{table_arn}/index/byUser"]},
        {"Effect": "Allow", "Action": ["apigateway:GET", "apigateway:PATCH"],
         "Resource": f"arn:aws:apigateway:{REGION}::/restapis/{api_id}/stages/dev"},
        {"Effect": "Allow",
         "Action": ["cognito-idp:AdminCreateUser", "cognito-idp:AdminSetUserPassword", "cognito-idp:AdminDeleteUser"],
         "Resource": f"arn:aws:cognito-idp:{REGION}:{account}:userpool/{pool_id}"}]}
    iam.create_role(RoleName=ROLE, AssumeRolePolicyDocument=json.dumps(trust), Tags=TAGS,
                    MaxSessionDuration=3600)
    iam.put_role_policy(RoleName=ROLE, PolicyName=f"{TAG}-policy", PolicyDocument=json.dumps(policy))
    iam.create_instance_profile(InstanceProfileName=ROLE, Tags=TAGS)
    iam.add_role_to_instance_profile(InstanceProfileName=ROLE, RoleName=ROLE)
    time.sleep(15)


def user_data(role: str, commit: str, environment: dict[str, str]) -> str:
    env = "\n".join(f"{k}={v}" for k, v in environment.items())
    script = (ROOT / "scripts" / "comparison" / "instance.sh").read_text()
    if CAMPAIGN in ("d", "e"):  # shutdown after 3 hours, throttle restore after 150 minutes
        script = script.replace("shutdown -h +170", "shutdown -h +180").replace(
            "--on-active=120min", "--on-active=150min")
    head, _, body = script.partition("\n")
    return f"{head}\nROLE={role}\nCOMMIT={commit}\nENV_LINES={shlex.quote(env)}\n{body}"


def image(role: str) -> str:
    name = f"/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-{ARCHITECTURE[role]}"
    return str(boto3.client("ssm", region_name=REGION).get_parameter(Name=name)["Parameter"]["Value"])


def launch(role: str, commit: str, environment: dict[str, str], subnet: str, group: str) -> str:
    ami = image(role)
    for attempt in range(10):
        try:
            tags = [*TAGS, {"Key": "Name", "Value": f"{TAG}-{role}"}]
            response = ec2.run_instances(
                ImageId=ami, InstanceType=TYPES[role], MinCount=1, MaxCount=1,
                IamInstanceProfile={"Name": ROLE},
                NetworkInterfaces=[{"DeviceIndex": 0, "SubnetId": subnet, "Groups": [group],
                                    "AssociatePublicIpAddress": True}],
                InstanceInitiatedShutdownBehavior="terminate",
                MetadataOptions={"HttpTokens": "required", "HttpPutResponseHopLimit": 2},
                UserData=user_data(role, commit, environment),
                TagSpecifications=[{"ResourceType": kind, "Tags": tags} for kind in ("instance", "volume")])
            return str(response["Instances"][0]["InstanceId"])
        except ClientError as error:
            if attempt == 9 or "Profile" not in str(error):
                raise
            time.sleep(10)
    raise AssertionError


def up() -> None:
    outputs, api_id = stack()
    commit = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    vpc = ec2.describe_vpcs(Filters=[{"Name": "is-default", "Values": ["true"]}])["Vpcs"][0]["VpcId"]
    # The default subnet of the second zone: the first zone had no t4g.small capacity.
    subnet = ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc]},
                                           {"Name": "default-for-az", "Values": ["true"]},
                                           {"Name": "availability-zone", "Values": [f"{REGION}b"]}])["Subnets"][0]
    only = os.environ.get("ONLY")  # repeat single runs with the resources that still exist
    if only:
        found = ec2.describe_security_groups(Filters=[{"Name": "group-name", "Values": [GROUP]}])
        group = found["SecurityGroups"][0]["GroupId"]
    else:
        create_role(create_table(), api_id, outputs["UserPoolId"])
        group = ec2.create_security_group(
            GroupName=GROUP, Description="temporary: server variant, from the load generator only", VpcId=vpc,
            TagSpecifications=[{"ResourceType": "security-group", "Tags": TAGS}])["GroupId"]
    shared = {"AWS_DEFAULT_REGION": REGION, "NOTES_TABLE_NAME": TABLE, "NOTES_USER_INDEX_NAME": "byUser"}
    loadgen = launch("loadgen", commit, {
        **shared, "CAMPAIGN": CAMPAIGN, "ONLY": only or "", "API_BASE_URL": outputs["ApiBaseUrl"],
        "REST_API_ID": api_id, "USER_POOL_ID": outputs["UserPoolId"],
        "COGNITO_DOMAIN": outputs["CognitoDomain"], "TOKEN_CLIENT_ID": outputs["UserPoolClientId"]},
        subnet["SubnetId"], group)
    ec2.get_waiter("instance_running").wait(InstanceIds=[loadgen])
    if only:
        print("launched for", only)
        return
    address = ec2.describe_instances(InstanceIds=[loadgen])["Reservations"][0]["Instances"][0]["PublicIpAddress"]
    ec2.authorize_security_group_ingress(GroupId=group, IpPermissions=[
        {"IpProtocol": "tcp", "FromPort": 8443, "ToPort": 8443, "IpRanges": [{"CidrIp": f"{address}/32"}]}])
    if not os.environ.get("ONLY"):
        launch("server", commit, {
            **shared, "CORS_ALLOW_ORIGIN": outputs["ApiBaseUrl"], "LOG_LEVEL": "INFO",
            "TOKEN_ISSUER": outputs["TokenIssuer"], "TOKEN_CLIENT_ID": outputs["UserPoolClientId"]},
            subnet["SubnetId"], group)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "setup.json").write_text(json.dumps({
        "launchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "commit": commit, "region": REGION,
        "availabilityZone": subnet["AvailabilityZone"], "instanceTypes": TYPES,
        "images": {role: image(role) for role in TYPES},
        "serverPath": "load generator to the public IP address of the server, TLS, security group allows only it",
    }, indent=2) + "\n")
    print("launched", commit[:7])


def instances() -> list[dict]:
    found = ec2.describe_instances(Filters=[{"Name": "tag-key", "Values": [TAG]}])["Reservations"]
    return [i for r in found for i in r["Instances"]]


def status() -> None:
    os.environ["NOTES_TABLE_NAME"] = TABLE
    from common import get

    for i in instances():
        print(i["InstanceType"], i["State"]["Name"], i["LaunchTime"].isoformat(timespec="minutes"))
    items = db.scan(TableName=TABLE, ProjectionExpression="noteId",
                    FilterExpression="begins_with(noteId, :p)",
                    ExpressionAttributeValues={":p": {"S": "result#"}})["Items"]
    print(sorted({i["noteId"]["S"].split("#")[1] for i in items if "-rows" not in i["noteId"]["S"]}))
    done = get("done")
    print("done:", done.decode() if done else None)


def fetch_d() -> None:
    os.environ["NOTES_TABLE_NAME"] = TABLE
    from common import get

    done = json.loads(get("done") or b"{}")
    runs, rows = [], ["run,t,op,status,ms,msFromDue" + (",bytes" if CAMPAIGN == "e" else "")]
    for name in done.get("runs", []):
        runs.append(json.loads(get(f"{CAMPAIGN}-{name}")))
        text = gzip.decompress(get(f"{CAMPAIGN}-{name}-rows")).decode()
        rows += [f"{name},{line}" for line in text.splitlines()]
    OUT.mkdir(parents=True, exist_ok=True)
    result = {"notes": done, "runs": runs,
              "loadGeneratorCpu": json.loads(get("loadgen-cpu") or b"[]"),
              "serverCpu": json.loads(get("server-cpu") or b"[]")}
    (OUT / "load.json").write_text(json.dumps(result, indent=1) + "\n")
    with gzip.open(OUT / "load-requests.csv.gz", "wt") as handle:
        handle.write("\n".join(rows) + "\n")
    for role in ("loadgen", "server"):
        log = get(f"log-{role}")
        if log:
            print(f"--- {role} log (end) ---\n" + log.decode(errors="replace")[-1500:])
    print(len(runs), "runs,", len(rows) - 1, "requests; stopped:", done.get("stopped"),
          "error:", done.get("error"), "throttle:", done.get("throttleAtEnd"))


def fetch() -> None:
    if CAMPAIGN in ("d", "e"):
        fetch_d()
        return
    os.environ["NOTES_TABLE_NAME"] = TABLE
    from common import get

    runs, rows = [], ["target,run,t,op,status,ms,msFromDue"]
    for target in ("serverless", "server"):
        for name in ("c01", "c02", "c04", "c08", "c16", "c32", "rate100", "c01-again"):
            summary = get(f"{target}-{name}")
            if summary:
                runs.append(json.loads(summary))
                text = gzip.decompress(get(f"{target}-{name}-rows") or gzip.compress(b"")).decode()
                rows += [f"{target},{name},{line}" for line in text.splitlines()]
    OUT.mkdir(parents=True, exist_ok=True)
    result = {"notes": json.loads(get("done") or b"{}"), "runs": runs,
              "loadGeneratorCpu": json.loads(get("loadgen-cpu") or b"[]"),
              "serverCpu": json.loads(get("server-cpu") or b"[]")}
    (OUT / "load-comparison.json").write_text(json.dumps(result, indent=1) + "\n")
    with gzip.open(OUT / "load-comparison-requests.csv.gz", "wt") as handle:
        handle.write("\n".join(rows) + "\n")
    for role in ("loadgen", "server"):
        log = get(f"log-{role}")
        if log:
            print(f"--- {role} log (end) ---\n" + log.decode(errors="replace")[-1500:])
    print(len(runs), "runs,", len(rows) - 1, "requests")


def down() -> None:
    running = [i["InstanceId"] for i in instances() if i["State"]["Name"] != "terminated"]
    if running:
        ec2.terminate_instances(InstanceIds=running)
        ec2.get_waiter("instance_terminated").wait(InstanceIds=running)
    for group in ec2.describe_security_groups(Filters=[{"Name": "tag-key", "Values": [TAG]}])["SecurityGroups"]:
        for attempt in range(20):
            try:
                ec2.delete_security_group(GroupId=group["GroupId"])
                break
            except ClientError:
                if attempt == 19:
                    raise
                time.sleep(15)
    try:
        tags = db.list_tags_of_resource(ResourceArn=db.describe_table(TableName=TABLE)["Table"]["TableArn"])["Tags"]
        if any(t["Key"] == TAG for t in tags):
            db.delete_table(TableName=TABLE)
            db.get_waiter("table_not_exists").wait(TableName=TABLE)
    except db.exceptions.ResourceNotFoundException:
        pass
    try:
        if any(t["Key"] == TAG for t in iam.get_role(RoleName=ROLE)["Role"].get("Tags", [])):
            iam.remove_role_from_instance_profile(InstanceProfileName=ROLE, RoleName=ROLE)
            iam.delete_instance_profile(InstanceProfileName=ROLE)
            iam.delete_role_policy(RoleName=ROLE, PolicyName=f"{TAG}-policy")
            iam.delete_role(RoleName=ROLE)
    except iam.exceptions.NoSuchEntityException:
        pass
    print("removed; instances left:", [i["State"]["Name"] for i in instances() if i["State"]["Name"] != "terminated"])


if __name__ == "__main__":
    {"up": up, "status": status, "fetch": fetch, "down": down}[sys.argv[1]]()
