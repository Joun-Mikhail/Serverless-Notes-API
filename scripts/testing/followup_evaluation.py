#!/usr/bin/env python3
"""Follow-up measurements on the deployed development stack.

    aws login    # boto3 refreshes the session itself; it needs botocore[crt]
    python scripts/testing/followup_evaluation.py env versions signout hmac latency
    python scripts/testing/followup_evaluation.py memory
    python scripts/testing/followup_evaluation.py throttle
    python scripts/testing/followup_evaluation.py load
    python scripts/testing/followup_evaluation.py metrics prices

`memory` temporarily changes the memory size of the GetNote function and `load` temporarily
raises the stage throttle. Both restore the original value, also after a failure, and read
it back. All other tests only send requests or read configuration. Each test creates its own
throw-away users and notes and deletes them. Outputs contain no account ID, e-mail address
or token.
"""

from __future__ import annotations

import argparse
import base64
import collections
import gzip
import hashlib
import hmac
import http.client
import io
import json
import os
import platform
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).parent))
from live_api_tests import api_full, hosted_ui_login, random_password  # noqa: E402

REGION = "eu-north-1"
STACK = "serverless-notes-dev"
STAGE = "dev"
FUNCTIONS = ["create-note", "list-notes", "get-note", "update-note", "delete-note"]
REDIRECT = "http://localhost:5173/auth/callback"
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evidence" / "followup-2026-12"
ORIGINAL_THROTTLE = (10.0, 20)
ORIGINAL_MEMORY = 256
MAX_LOAD_REQUESTS = 400_000  # cost limit for the load test

cfn = boto3.client("cloudformation", region_name=REGION)
lam = boto3.client("lambda", region_name=REGION)
apigw = boto3.client("apigateway", region_name=REGION)
cognito = boto3.client("cognito-idp", region_name=REGION)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def scrub(text: str) -> str:
    text = re.sub(r"(?<![0-9a-f-])\d{12}(?![0-9a-f])", "<account>", text)
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", text)


def save(name: str, data: dict[str, Any]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(scrub(json.dumps(data, indent=2, default=str)) + "\n", encoding="utf-8")
    print(f"wrote {name}")


def outputs() -> dict[str, str]:
    stack = cfn.describe_stacks(StackName=STACK)["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}


def rest_api_id() -> str:
    return cfn.describe_stack_resource(StackName=STACK, LogicalResourceId="NotesApi")[
        "StackResourceDetail"]["PhysicalResourceId"]


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, max(0, round(q * len(ordered)) - 1))], 2)


def stats(values: list[float]) -> dict[str, Any]:
    return {"n": len(values), "min": round(min(values), 2) if values else None,
            "median": pct(values, 0.5), "p95": pct(values, 0.95), "p99": pct(values, 0.99),
            "max": round(max(values), 2) if values else None,
            "mean": round(sum(values) / len(values), 2) if values else None}


class TestUser:
    """A throw-away user with some notes; everything is removed on exit."""

    def __init__(self, notes: int = 5) -> None:
        self.n = notes
        self.note_ids: list[str] = []

    def __enter__(self) -> TestUser:
        self.out = outputs()
        self.base = self.out["ApiBaseUrl"]
        self.email = f"eval-{secrets.token_hex(4)}@example.com"
        self.password = random_password()
        pool = self.out["UserPoolId"]
        cognito.admin_create_user(UserPoolId=pool, Username=self.email, MessageAction="SUPPRESS",
                                  UserAttributes=[{"Name": "email", "Value": self.email},
                                                  {"Name": "email_verified", "Value": "true"}])
        cognito.admin_set_user_password(UserPoolId=pool, Username=self.email,
                                        Password=self.password, Permanent=True)
        self.login()
        for i in range(self.n):
            status, body = self.call("POST", "/notes", {"title": f"Eval note {i}", "content": "seed"})
            if status != 201:
                raise RuntimeError(f"seeding failed with HTTP {status}")
            self.note_ids.append(body["data"]["noteId"])
        return self

    def login(self) -> None:
        self.tokens = hosted_ui_login(self.out["CognitoDomain"], self.out["UserPoolClientId"],
                                      REDIRECT, self.email, self.password)
        self.token = self.tokens["access_token"]

    def call(self, method: str, path: str, body: Any = None, token: str | None = None) -> tuple[int, Any]:
        for attempt in range(8):
            status, payload, _ = api_full(self.base, method, path, token or self.token, body)
            if status != 429:
                break
            time.sleep(1 + attempt)
        return status, payload

    def __exit__(self, *_: Any) -> None:
        try:
            self.login()
            for note in self.note_ids:
                self.call("DELETE", f"/notes/{note}")
        finally:
            cognito.admin_delete_user(UserPoolId=self.out["UserPoolId"], Username=self.email)


# --- configuration -----------------------------------------------------------------------
def throttle_now() -> tuple[float, int]:
    settings = apigw.get_stage(restApiId=rest_api_id(), stageName=STAGE)["methodSettings"]["*/*"]
    return settings["throttlingRateLimit"], settings["throttlingBurstLimit"]


def set_throttle(rate: float, burst: int) -> None:
    apigw.update_stage(restApiId=rest_api_id(), stageName=STAGE, patchOperations=[
        {"op": "replace", "path": "/*/*/throttling/rateLimit", "value": str(rate)},
        {"op": "replace", "path": "/*/*/throttling/burstLimit", "value": str(burst)}])


def memory_now() -> dict[str, int]:
    return {f: lam.get_function_configuration(FunctionName=f"{STACK}-{f}")["MemorySize"]
            for f in FUNCTIONS}


def set_memory(function: str, size: int) -> None:
    lam.update_function_configuration(FunctionName=f"{STACK}-{function}", MemorySize=size)
    lam.get_waiter("function_updated_v2").wait(FunctionName=f"{STACK}-{function}",
                                              WaiterConfig={"Delay": 1, "MaxAttempts": 120})


def restore(action: Any, minutes: int = 15) -> None:
    """Repeat a restoring call until it succeeds, so that a network outage cannot skip it."""
    deadline = time.time() + minutes * 60
    while True:
        try:
            action()
            return
        except Exception as error:
            if time.time() > deadline:
                raise
            print(f"restore failed, retrying: {type(error).__name__}", flush=True)
            time.sleep(10)


def environment() -> dict[str, Any]:
    """Client machine and network. The country is inferred from the CloudFront edge location."""
    domain = "d11c0a7q5fx9qi.cloudfront.net"
    with urllib.request.urlopen(f"https://{domain}/", timeout=30) as response:  # noqa: S310
        edge = response.headers.get("x-amz-cf-pop", "")
    cpu = next((line.split(":", 1)[1].strip() for line in
                Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), "")
    mem = int(Path("/proc/meminfo").read_text().split()[1]) // (1024 * 1024)
    pings = []
    host = urllib.parse.urlsplit(outputs()["ApiBaseUrl"]).netloc
    for _ in range(10):
        started = time.perf_counter()
        sock = socket.create_connection((host, 443), timeout=30)
        pings.append((time.perf_counter() - started) * 1000)
        sock.close()
    return {"recordedAt": now(), "cloudFrontEdge": edge, "cpu": cpu, "logicalCpus": os.cpu_count(),
            "memoryGiB": mem, "os": platform.platform(), "python": platform.python_version(),
            "network": "shared or public network used while travelling (not a home connection)",
            "tcpConnectMsToApi": stats(pings)}


# --- a) deployed version -----------------------------------------------------------------
def versions() -> None:
    head = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    result: dict[str, Any] = {"checkedAt": now(), "gitHead": head, "functions": {}}
    local = {p.relative_to(ROOT / "backend" / "src").as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
             for p in (ROOT / "backend" / "src").rglob("*.py")}
    for name in FUNCTIONS:
        info = lam.get_function(FunctionName=f"{STACK}-{name}")
        with urllib.request.urlopen(info["Code"]["Location"], timeout=60) as response:  # noqa: S310
            archive = zipfile.ZipFile(io.BytesIO(response.read()))
        deployed = {n: archive.read(n).replace(b"\r\n", b"\n") for n in archive.namelist()
                    if n.startswith("notes_api/") and n.endswith(".py")}
        result["functions"][name] = {
            "codeSha256": info["Configuration"]["CodeSha256"], "files": len(deployed),
            "different": sorted(n for n, data in deployed.items() if local.get(n) != data),
            "missingInDeployment": sorted(n for n in local if n.startswith("notes_api/") and n not in deployed)}
    body = cfn.get_template(StackName=STACK, TemplateStage="Original")["TemplateBody"]
    strip = lambda text: [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")  # noqa: E731
                          if line.strip() and "CodeUri" not in line]
    repo = strip((ROOT / "infrastructure" / "template.yaml").read_text(encoding="utf-8"))
    live = strip(body if isinstance(body, str) else json.dumps(body))
    import difflib
    result["templateDiff"] = [d for d in difflib.unified_diff(repo, live, lineterm="", n=0)][:80]
    save("a-deployed-version.json", result)


# --- b) version conflict -----------------------------------------------------------------
def conflict() -> None:
    steps: list[dict[str, Any]] = []
    with TestUser(notes=1) as user:
        note = f"/notes/{user.note_ids[0]}"

        def step(text: str, method: str, body: Any = None) -> None:
            status, payload = user.call(method, note, body)
            data = (payload or {}).get("data") or {}
            steps.append({"step": text, "status": status, "version": data.get("version"),
                          "errorCode": ((payload or {}).get("error") or {}).get("code")})

        content = {"title": "v", "content": "c"}
        step("PUT with version 1", "PUT", {**content, "version": 1})
        step("PUT again with version 1 (stale)", "PUT", {**content, "version": 1})
        step("GET after the conflict", "GET")
        step("DELETE", "DELETE")
        step("PUT after DELETE", "PUT", content)
        step("GET after that PUT", "GET")
    save("b-version-conflict.json", {"runAt": now(), "steps": steps})


# --- c) sign-out -------------------------------------------------------------------------
def signout() -> None:
    result: dict[str, Any] = {"runAt": now()}
    with TestUser(notes=1) as user:
        token, refresh = user.token, user.tokens["refresh_token"]
        result["beforeSignOut"] = user.call("GET", "/notes", token=token)[0]
        try:
            cognito.global_sign_out(AccessToken=token)
            result["globalSignOut"] = "succeeded"
        except ClientError as error:
            result["globalSignOut"] = f"rejected: {error.response['Error']['Message']}"
            cognito.admin_user_global_sign_out(UserPoolId=user.out["UserPoolId"], Username=user.email)
            result["adminUserGlobalSignOut"] = "succeeded"
        result["accessTokenAfter"] = {}
        for delay in (0, 30, 60, 300):
            time.sleep(delay - (result.get("_slept") or 0))
            result["_slept"] = delay
            result["accessTokenAfter"][f"{delay}s"] = user.call("GET", "/notes", token=token)[0]
        result.pop("_slept")
        form = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": refresh,
                                       "client_id": user.out["UserPoolClientId"]}).encode()
        try:
            with urllib.request.urlopen(f"{user.out['CognitoDomain']}/oauth2/token", data=form,  # noqa: S310
                                        timeout=30) as response:
                result["refreshTokenAfter"] = {"status": response.status}
        except urllib.error.HTTPError as error:
            result["refreshTokenAfter"] = {"status": error.code,
                                           "error": json.loads(error.read()).get("error")}
    save("c-sign-out.json", result)


def revoke() -> None:
    """The web client's sign-out: revoke the refresh token, then reuse the access token."""
    result: dict[str, Any] = {"runAt": now()}
    with TestUser(notes=1) as user:
        token, refresh = user.token, user.tokens["refresh_token"]
        form = urllib.parse.urlencode({"token": refresh, "client_id": user.out["UserPoolClientId"]}).encode()
        with urllib.request.urlopen(f"{user.out['CognitoDomain']}/oauth2/revoke", data=form,  # noqa: S310
                                    timeout=30) as response:
            result["revokeStatus"] = response.status
        time.sleep(5)
        result["accessTokenAfter"] = {"5s": user.call("GET", "/notes", token=token)[0]}
        time.sleep(295)
        result["accessTokenAfter"]["300s"] = user.call("GET", "/notes", token=token)[0]
    save("c-revoke.json", result)


# --- d) algorithm confusion with the public key ------------------------------------------
def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def der(tag: int, body: bytes) -> bytes:
    n = len(body)
    head = bytes([n]) if n < 128 else bytes([0x80 | ((n.bit_length() + 7) // 8)]) + n.to_bytes(
        (n.bit_length() + 7) // 8, "big")
    return bytes([tag]) + head + body


def rsa_public_keys(n: int, e: int) -> dict[str, bytes]:
    integer = lambda v: der(2, v.to_bytes(v.bit_length() // 8 + 1, "big"))  # noqa: E731
    pkcs1 = der(0x30, integer(n) + integer(e))
    algorithm = der(0x30, bytes.fromhex("06092a864886f70d010101") + b"\x05\x00")
    spki = der(0x30, algorithm + der(3, b"\x00" + pkcs1))

    def pem(label: str, data: bytes) -> bytes:
        text = base64.b64encode(data).decode()
        lines = "\n".join(text[i:i + 64] for i in range(0, len(text), 64))
        return f"-----BEGIN {label}-----\n{lines}\n-----END {label}-----\n".encode()

    return {"SPKI PEM": pem("PUBLIC KEY", spki), "SPKI PEM without final newline": pem("PUBLIC KEY", spki)[:-1],
            "SPKI DER": spki, "PKCS1 PEM": pem("RSA PUBLIC KEY", pkcs1)}


def hmac_test() -> None:
    result: dict[str, Any] = {"runAt": now(), "variants": []}
    with TestUser(notes=1) as user:
        header, payload, _ = user.token.split(".")
        head = json.loads(unb64(header))
        issuer = json.loads(unb64(payload))["iss"]
        with urllib.request.urlopen(f"{issuer}/.well-known/jwks.json", timeout=30) as response:  # noqa: S310
            key = next(k for k in json.loads(response.read())["keys"] if k["kid"] == head["kid"])
        result["controlWithGenuineToken"] = user.call("GET", "/notes")[0]
        forged_header = b64(json.dumps({"kid": head["kid"], "alg": "HS256"}).encode())
        signing_input = f"{forged_header}.{payload}"
        keys = rsa_public_keys(int.from_bytes(unb64(key["n"]), "big"), int.from_bytes(unb64(key["e"]), "big"))
        for label, secret in keys.items():
            signature = b64(hmac.new(secret, signing_input.encode(), hashlib.sha256).digest())
            status = user.call("GET", "/notes", token=f"{signing_input}.{signature}")[0]
            result["variants"].append({"hmacSecret": label, "status": status})
    save("d-hs256-public-key.json", result)


# --- e) latency split --------------------------------------------------------------------
CURL_FORMAT = ("%{http_code} %{time_namelookup} %{time_connect} %{time_appconnect} "
               "%{time_starttransfer} %{time_total} %{num_connects}\\n")


def curl_run(url: str, header_file: str, count: int, reuse: bool) -> list[dict[str, Any]]:
    rows = []
    base = ["curl", "-s", "--http1.1", "-H", f"@{header_file}", "-w", CURL_FORMAT]
    if reuse:
        command = [*base[:], "--rate", "5/s"]
        for _ in range(count):
            command += ["-o", "/dev/null", url]
        lines = subprocess.check_output(command, text=True).splitlines()
    else:
        lines = []
        for _ in range(count):
            lines.append(subprocess.check_output([*base, "-o", "/dev/null", url], text=True).strip())
            time.sleep(0.2)
    for line in lines:
        code, dns, tcp, tls, first, total, connects = line.split()
        rows.append({"status": int(code), "dnsMs": float(dns) * 1000, "tcpMs": float(tcp) * 1000,
                     "tlsMs": float(tls) * 1000, "firstByteMs": float(first) * 1000,
                     "totalMs": float(total) * 1000, "newConnections": int(connects)})
    return rows


def split(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Phase durations; a reused connection has no DNS, TCP or TLS phase."""
    new = [r for r in rows if r["newConnections"]]
    reused = [r for r in rows if not r["newConnections"]]
    part = lambda group, f: stats([f(r) for r in group]) if group else None  # noqa: E731
    return {
        "newConnection": {"dns": part(new, lambda r: r["dnsMs"]),
                          "tcp": part(new, lambda r: r["tcpMs"] - r["dnsMs"]),
                          "tls": part(new, lambda r: r["tlsMs"] - r["tcpMs"]),
                          "requestToFirstByte": part(new, lambda r: r["firstByteMs"] - r["tlsMs"]),
                          "total": part(new, lambda r: r["totalMs"])},
        "reusedConnection": {"requestToFirstByte": part(reused, lambda r: r["firstByteMs"]),
                             "total": part(reused, lambda r: r["totalMs"])},
        "statusCounts": dict(collections.Counter(r["status"] for r in rows)),
    }


def next_minute() -> datetime:
    time.sleep(60 - time.time() % 60 + 1)
    return datetime.now(UTC).replace(second=0, microsecond=0)


def latency() -> None:
    with TestUser(notes=1) as user, tempfile.TemporaryDirectory() as tmp:
        header = Path(tmp, "h")
        header.write_text(f"Authorization: Bearer {user.token}\n")
        url = f"{user.base}/notes/{user.note_ids[0]}"
        windows, results = {}, {}
        for label, reuse in (("new", False), ("reused", True)):
            start = next_minute()
            rows = curl_run(url, str(header), 100, reuse)
            end = datetime.now(UTC)
            windows[label] = {"start": start, "end": end}
            results[label] = split(rows)
            results[label]["rows"] = rows
        next_minute()
    save("e-latency-split.json", {"runAt": now(), "request": "GET /notes/{id}", "requestsPerRun": 100,
                                  "curlRuns": results, "windows": windows})


# --- f) memory ---------------------------------------------------------------------------
def report_line(log: str) -> dict[str, float]:
    def number(name: str) -> float | None:
        found = re.search(rf"(?<![\w ]){name}: ([\d.]+)", log) or re.search(rf"\t{name}: ([\d.]+)", log)
        return float(found.group(1)) if found else None

    return {"durationMs": number("Duration"), "billedMs": number("Billed Duration"),
            "memoryMb": number("Memory Size"), "maxUsedMb": number("Max Memory Used"),
            "initMs": number("Init Duration")}


def memory() -> None:
    sizes, rounds, warm = [128, 256, 512, 1024], 20, 5
    before = memory_now()
    assert set(before.values()) == {ORIGINAL_MEMORY}, before
    rows: list[dict[str, Any]] = []
    with TestUser(notes=1) as user:
        claims = json.loads(unb64(user.token.split(".")[1]))
        event = {"httpMethod": "GET", "path": f"/notes/{user.note_ids[0]}",
                 "pathParameters": {"id": user.note_ids[0]}, "headers": {}, "body": None,
                 "queryStringParameters": None,
                 "requestContext": {"requestId": "memory-test", "authorizer": {"claims": {
                     "sub": claims["sub"], "token_use": "access", "scope": claims["scope"]}}}}
        try:
            for round_number in range(rounds):
                for size in sizes:
                    set_memory("get-note", size)  # the change forces a new execution environment
                    for call in range(1 + warm):
                        response = lam.invoke(FunctionName=f"{STACK}-get-note", LogType="Tail",
                                              Payload=json.dumps(event).encode())
                        status = json.loads(response["Payload"].read()).get("statusCode")
                        log = base64.b64decode(response["LogResult"]).decode()
                        line = report_line(log[log.rindex("REPORT "):])
                        rows.append({"size": size, "round": round_number, "call": call,
                                     "status": status, **line})
                print(f"round {round_number + 1}/{rounds}")
        finally:
            restore(lambda: set_memory("get-note", ORIGINAL_MEMORY))
    after = memory_now()
    summary = {}
    for size in sizes:
        cold = [r for r in rows if r["size"] == size and r["initMs"] is not None]
        hot = [r for r in rows if r["size"] == size and r["initMs"] is None]
        summary[size] = {
            "coldStarts": len(cold), "initMs": stats([r["initMs"] for r in cold]),
            "coldDurationMs": stats([r["durationMs"] for r in cold]),
            "coldBilledMs": stats([r["billedMs"] for r in cold]),
            "warmDurationMs": stats([r["durationMs"] for r in hot]),
            "warmBilledMs": stats([r["billedMs"] for r in hot]),
            "maxMemoryUsedMb": max(r["maxUsedMb"] for r in cold + hot),
            "statusCounts": dict(collections.Counter(r["status"] for r in cold + hot))}
    save("f-memory.json", {"runAt": now(), "function": "get-note", "invocation": "direct Lambda invoke",
                           "rounds": rounds, "warmPerRound": warm, "summary": summary,
                           "memoryBefore": before, "memoryAfter": after,
                           "restored": before == after, "rows": rows})


# --- g, h) load --------------------------------------------------------------------------
class Sender:
    """One keep-alive connection per thread."""

    def __init__(self, user: TestUser) -> None:
        parsed = urllib.parse.urlsplit(user.base)
        self.host, self.prefix, self.user = parsed.netloc, parsed.path, user
        self.conn: http.client.HTTPSConnection | None = None

    def send(self, op: str, note: str) -> tuple[int, float]:
        method, path, body = {
            "get": ("GET", f"/notes/{note}", None),
            "list": ("GET", "/notes?limit=20", None),
            "put": ("PUT", f"/notes/{note}", '{"title":"Load test note","content":"seed"}'),
        }[op]
        headers = {"Authorization": f"Bearer {self.user.token}", "Content-Type": "application/json"}
        started = time.perf_counter()
        try:
            if self.conn is None:
                self.conn = http.client.HTTPSConnection(self.host, timeout=30)
            self.conn.request(method, self.prefix + path, body=body, headers=headers)
            response = self.conn.getresponse()
            response.read()
            status = response.status
            if response.will_close:
                self.conn.close()
                self.conn = None
        except (OSError, http.client.HTTPException):
            status, self.conn = 0, None
        return status, (time.perf_counter() - started) * 1000


MIX = ["get", "list", "get", "put", "get", "list", "get", "put", "get", "list"]  # 50/30/20


def drive(user: TestUser, clients: int, seconds: float, ops: list[str],
          rate: float | None = None) -> list[tuple[float, str, int, float]]:
    rows: list[tuple[float, str, int, float]] = []
    counter = iter(range(10**9))
    lock = threading.Lock()
    start = time.perf_counter()

    def worker(number: int) -> None:
        sender = Sender(user)
        local: list[tuple[float, str, int, float]] = []
        next_at = start + (number / rate if rate else 0)
        while True:
            if rate:
                delay = next_at - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
                next_at += clients / rate
            if time.perf_counter() - start >= seconds:
                break
            with lock:
                index = next(counter)
            op = ops[index % len(ops)]
            status, ms = sender.send(op, user.note_ids[index % len(user.note_ids)])
            local.append((round(time.perf_counter() - start, 3), op, status, round(ms, 2)))
        with lock:
            rows.extend(local)

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(clients)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return rows


def throttle() -> None:
    assert throttle_now() == ORIGINAL_THROTTLE, throttle_now()
    runs = []
    with TestUser(notes=5) as user:
        for repeat in range(3):
            for label, ops in (("one method", ["get"]), ("three methods", ["get", "list", "put"])):
                time.sleep(45)
                rows = drive(user, 8, 30, ops, rate=30)
                by_op = {op: dict(collections.Counter(s for _, o, s, _ in rows if o == op)) for op in ops}
                runs.append({"run": repeat + 1, "load": label, "sent": len(rows), "seconds": 30,
                             "targetRps": 30, "statusCounts": dict(collections.Counter(r[2] for r in rows)),
                             "byOperation": by_op,
                             "successfulRps": round(sum(r[2] == 200 for r in rows) / 30, 2)})
                print(runs[-1]["load"], runs[-1]["statusCounts"])
    save("g-throttling.json", {"runAt": now(), "stageThrottle": "10 req/s, burst 20 per method",
                               "clients": 8, "connections": "reused", "runs": runs})


def cpu_times() -> tuple[float, float]:
    values = [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    return sum(values) - values[3] - values[4], sum(values)


def load() -> None:
    levels, warmup, measured = [1, 2, 4, 8, 16, 32], 30, 180
    before = throttle_now()
    assert before == ORIGINAL_THROTTLE, before
    results: list[dict[str, Any]] = []
    raw: list[str] = ["level,t,op,status,ms"]
    total = 0
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    with TestUser(notes=5) as user:
        try:
            set_throttle(2000, 1000)
            time.sleep(60)  # let the new setting take effect
            for clients in levels:
                if total > MAX_LOAD_REQUESTS:
                    break
                user.login()
                started = datetime.now(UTC)
                cpu0, proc0 = cpu_times(), time.process_time()
                rows = drive(user, clients, warmup + measured, MIX)
                cpu1, proc1 = cpu_times(), time.process_time()
                total += len(rows)
                kept = [r for r in rows if r[0] >= warmup]
                ok = [r for r in kept if r[2] == 200]
                duration = warmup + measured
                seconds = collections.Counter(int(r[0]) for r in ok)
                per_second = [seconds.get(s, 0) for s in range(warmup, duration)]
                results.append({
                    "clients": clients, "windowStart": started, "windowEnd": datetime.now(UTC),
                    "warmupSeconds": warmup, "measuredSeconds": measured,
                    "warmupRequests": len(rows) - len(kept), "requests": len(kept),
                    "statusCounts": dict(collections.Counter(r[2] for r in kept)),
                    "warmupStatusCounts": dict(collections.Counter(r[2] for r in rows if r[0] < warmup)),
                    "successfulRps": round(len(ok) / measured, 2),
                    "latencyMs": stats([r[3] for r in ok]),
                    "latencyMsByOperation": {op: stats([r[3] for r in ok if r[1] == op])
                                             for op in ("get", "list", "put")},
                    "successPerSecond": per_second,
                    "clientProcessCpuCores": round((proc1 - proc0) / duration, 3),
                    "clientMachineCpuBusy": round((cpu1[0] - cpu0[0]) / (cpu1[1] - cpu0[1]), 3),
                })
                raw += [f"{clients},{t},{op},{s},{ms}" for t, op, s, ms in rows]
                r = results[-1]
                print(clients, r["successfulRps"], r["latencyMs"]["median"], r["statusCounts"],
                      r["clientProcessCpuCores"], flush=True)
                time.sleep(15)
        finally:
            restore(lambda: set_throttle(*before))
            restored = throttle_now()
            print("throttle restored:", restored)
    OUT.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT / "h-load-requests.csv.gz", "wt") as handle:
        handle.write("\n".join(raw) + "\n")
    save("h-load.json", {"runAt": now(), "mix": "50 % GET by id, 30 % list, 20 % PUT",
                         "connections": "one reused connection per client, closed loop",
                         "temporaryThrottle": "2000 req/s, burst 1000", "totalRequests": total,
                         "throttleBefore": before, "throttleAfter": restored,
                         "restored": restored == before, "levels": results})


# --- CloudWatch --------------------------------------------------------------------------
def insights(start: datetime, end: datetime, query: str) -> list[dict[str, str]]:
    logs = boto3.client("logs", region_name=REGION)
    groups = [f"/aws/lambda/{STACK}-{f}" for f in FUNCTIONS]
    query_id = logs.start_query(logGroupNames=groups, startTime=int(start.timestamp()),
                                endTime=int(end.timestamp()) + 1, queryString=query)["queryId"]
    while True:
        response = logs.get_query_results(queryId=query_id)
        if response["status"] not in ("Scheduled", "Running"):
            break
        time.sleep(2)
    return [{f["field"]: f["value"] for f in row} for row in response["results"]]


def metric(namespace: str, name: str, dimensions: dict[str, str], start: datetime, end: datetime,
           statistics_: list[str], extended: list[str] | None = None) -> list[dict[str, Any]]:
    cloudwatch = boto3.client("cloudwatch", region_name=REGION)
    kwargs: dict[str, Any] = {"Namespace": namespace, "MetricName": name, "StartTime": start,
                              "EndTime": end, "Period": 3600,
                              "Dimensions": [{"Name": k, "Value": v} for k, v in dimensions.items()]}
    results = []
    if statistics_:
        results += cloudwatch.get_metric_statistics(Statistics=statistics_, **kwargs)["Datapoints"]
    if extended:
        results += cloudwatch.get_metric_statistics(ExtendedStatistics=extended, **kwargs)["Datapoints"]
    for point in results:
        point.pop("Timestamp", None)
    return results


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text)


REPORTS = ('filter @type = "REPORT" | stats count(*) as invocations, count(@initDuration) as coldStarts, '
           "avg(@initDuration) as initMs, pct(@duration, 50) as medianMs, pct(@duration, 95) as p95Ms, "
           "max(@duration) as maxMs by @log")


def metrics() -> None:
    api = {"ApiName": apigw.get_rest_api(restApiId=rest_api_id())["name"], "Stage": STAGE}
    result: dict[str, Any] = {"runAt": now(), "latency": {}, "load": []}
    e = json.loads((OUT / "e-latency-split.json").read_text())
    for label, window in e["windows"].items():
        start, end = parse_time(window["start"]), parse_time(window["end"]) + timedelta(seconds=60)
        end = end.replace(second=0, microsecond=0)
        result["latency"][label] = {
            name: metric("AWS/ApiGateway", name, api, start, end, ["Average", "SampleCount"],
                         ["p50", "p95"]) for name in ("Latency", "IntegrationLatency")}
        result["latency"][label]["lambda"] = insights(start, end, REPORTS)
    h = json.loads((OUT / "h-load.json").read_text())
    for level in h["levels"]:
        start, end = parse_time(level["windowStart"]), parse_time(level["windowEnd"])
        rows = insights(start, end, REPORTS)
        for row in rows:
            row["@log"] = row["@log"].split(":", 1)[-1]
        concurrency = [metric("AWS/Lambda", "ConcurrentExecutions", {}, start - timedelta(seconds=60),
                              end + timedelta(seconds=60), ["Maximum"])]
        result["load"].append({"clients": level["clients"], "lambda": rows,
                               "accountMaxConcurrentExecutions": concurrency[0]})
    for label in result["latency"].values():
        for row in label["lambda"]:
            row["@log"] = row["@log"].split(":", 1)[-1]
    save("metrics.json", result)


# --- i) prices ---------------------------------------------------------------------------
def prices() -> None:
    pricing = boto3.client("pricing", region_name="us-east-1")

    def query(service: str, filters: dict[str, str]) -> list[dict[str, Any]]:
        found = []
        pages = pricing.get_paginator("get_products").paginate(
            ServiceCode=service, Filters=[{"Type": "TERM_MATCH", "Field": k, "Value": v}
                                          for k, v in filters.items()])
        for page in pages:
            for item in map(json.loads, page["PriceList"]):
                for term in item["terms"].get("OnDemand", {}).values():
                    for dimension in term["priceDimensions"].values():
                        attributes = item["product"]["attributes"]
                        found.append({"usagetype": attributes.get("usagetype"),
                                      "instanceType": attributes.get("instanceType"),
                                      "description": dimension["description"], "unit": dimension["unit"],
                                      "usd": dimension["pricePerUnit"].get("USD"),
                                      "publicationDate": item.get("publicationDate")})
        return found

    result: dict[str, Any] = {"queriedAt": now(), "region": REGION, "source": "AWS Price List Query API",
                              "apiGateway": query("AmazonApiGateway", {"regionCode": REGION})}
    result["ec2"] = []
    for kind in ("t4g.nano", "t4g.micro", "t4g.small", "t4g.medium", "t3.micro", "m7g.large"):
        result["ec2"] += query("AmazonEC2", {"regionCode": REGION, "instanceType": kind,
                                             "operatingSystem": "Linux", "tenancy": "Shared",
                                             "preInstalledSw": "NA", "capacitystatus": "Used"})
    result["lambda"] = [r for r in query("AWSLambda", {"regionCode": REGION})
                        if "ARM" in (r["usagetype"] or "")]
    save("i-prices.json", result)


STEPS = {"env": lambda: save("environment.json", environment()), "versions": versions,
         "conflict": conflict, "signout": signout, "revoke": revoke, "hmac": hmac_test, "latency": latency,
         "memory": memory, "throttle": throttle, "load": load, "metrics": metrics, "prices": prices}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("steps", nargs="+", choices=STEPS)
    failed = []
    for step in parser.parse_args().steps:
        print(f"== {step} {now()}", flush=True)
        try:
            STEPS[step]()
        except Exception as error:  # noqa: BLE001 - log it and continue with the next test
            print(scrub(f"!! {step} failed: {type(error).__name__}: {error}"), flush=True)
            failed.append(step)
    print("failed:", failed)
