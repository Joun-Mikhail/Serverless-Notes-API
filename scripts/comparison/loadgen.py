"""Load generator of campaign C, run on its own instance in the region.

    python loadgen.py run       # both targets, one after the other
    python loadgen.py restore   # put the stage throttle back (also used by a timer)

For each target: closed-loop levels of 1 to 32 clients, one run with a fixed arrival rate,
and the one-client level again. Each run lasts 30 s of warm-up, which is left out of the
results, and 180 s of measurement. The serverless target needs a raised stage throttle for
the duration of its runs; it is restored by this program, also after a failure.
"""

from __future__ import annotations

import collections
import gzip
import http.client
import json
import multiprocessing
import os
import secrets
import ssl
import sys
import threading
import time
import urllib.parse
from datetime import UTC, datetime
from typing import Any

import boto3
from common import REGION, CpuSampler, get, put
from live_api_tests import hosted_ui_login, random_password

LEVELS = [1, 2, 4, 8, 16, 32]
WARMUP, MEASURED = 30, 180
FIXED_RATE = 100  # requests per second, the same for both targets
FIXED_THREADS = 64
MIX = ["get", "list", "get", "put", "get", "list", "get", "put", "get", "list"]  # 50/30/20
ORIGINAL_THROTTLE = (10.0, 20)
MAX_REQUESTS = 2_000_000  # per target, cost limit
REDIRECT = "http://localhost:5173/auth/callback"
PUT_BODY = '{"title":"Load test note","content":"seed"}'


class Client:
    """One keep-alive HTTPS connection."""

    def __init__(self, base: str, certificate: str | None, token: str) -> None:
        url = urllib.parse.urlsplit(base)
        self.host, self.prefix = url.netloc, url.path
        self.context = ssl.create_default_context(cadata=certificate) if certificate else ssl.create_default_context()
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        self.connection: http.client.HTTPSConnection | None = None

    def request(self, method: str, path: str, body: str | None = None) -> tuple[int, bytes]:
        try:
            if self.connection is None:
                self.connection = http.client.HTTPSConnection(self.host, timeout=30, context=self.context)
            self.connection.request(method, self.prefix + path, body=body, headers=self.headers)
            response = self.connection.getresponse()
            payload = response.read()
            if response.will_close:
                self.connection.close()
                self.connection = None
            return response.status, payload
        except (OSError, http.client.HTTPException):
            self.connection = None
            return 0, b""

    def operation(self, name: str, note: str) -> int:
        if name == "get":
            return self.request("GET", f"/notes/{note}")[0]
        if name == "list":
            return self.request("GET", "/notes?limit=20")[0]
        return self.request("PUT", f"/notes/{note}", PUT_BODY)[0]


def _process(job: dict[str, Any], number: int, processes: int, pipe: Any) -> None:
    """One operating system process with its share of the client threads."""
    rows: list[tuple[float, str, int, float, float]] = []
    lock = threading.Lock()
    duration, rate, start = WARMUP + MEASURED, job["rate"], job["start"]
    threads_total = FIXED_THREADS if rate else job["clients"]
    counter = {"next": number}  # request numbers of this process: number, number + processes, ...

    def thread() -> None:
        client = Client(job["base"], job["certificate"], job["token"])
        local = []
        while True:
            with lock:
                index = counter["next"]
                counter["next"] += processes
            if rate:  # open model: request i is due at start + i / rate, whatever came before
                due = start + index / rate
                if due >= start + duration:
                    break
                time.sleep(max(0.0, due - time.time()))
            else:  # closed loop: the next request follows the previous response
                due = time.time()
                if due >= start + duration:
                    break
            op = MIX[index % len(MIX)]
            sent = time.time()
            status = client.operation(op, job["notes"][index % len(job["notes"])])
            done = time.time()
            local.append((round((due if rate else done) - start, 3), op, status,
                          round((done - sent) * 1000, 2), round((done - due) * 1000, 2)))
        with lock:
            rows.extend(local)

    count = len(range(number, threads_total, processes))
    time.sleep(max(0.0, start - time.time()))
    workers = [threading.Thread(target=thread) for _ in range(count)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    pipe.send(rows)
    pipe.close()


def drive(job: dict[str, Any]) -> list[tuple[float, str, int, float, float]]:
    processes = min(os.cpu_count() or 1, FIXED_THREADS if job["rate"] else job["clients"])
    job["start"] = time.time() + 2
    running = []
    for number in range(processes):
        here, there = multiprocessing.Pipe(duplex=False)
        child = multiprocessing.Process(target=_process, args=(job, number, processes, there))
        child.start()
        there.close()
        running.append((child, here))
    rows: list[tuple[float, str, int, float, float]] = []
    for child, pipe in running:
        rows += pipe.recv()
        child.join()
    return rows


def percentile(ordered: list[float], q: float) -> float | None:
    """Nearest rank, as in the earlier campaigns."""
    if not ordered:
        return None
    return round(ordered[min(len(ordered) - 1, max(0, round(q * len(ordered)) - 1))], 2)


def statistics(values: list[float]) -> dict[str, Any]:
    ordered = sorted(values)
    return {"n": len(ordered), "median": percentile(ordered, 0.5), "p95": percentile(ordered, 0.95),
            "p99": percentile(ordered, 0.99), "max": ordered[-1] if ordered else None,
            "mean": round(sum(ordered) / len(ordered), 2) if ordered else None}


class User:
    """A throw-away account with five notes on one target."""

    def __init__(self, base: str, certificate: str | None) -> None:
        self.base, self.certificate = base, certificate
        self.pool = os.environ["USER_POOL_ID"]
        self.cognito = boto3.client("cognito-idp", region_name=REGION)
        self.email = f"eval-{secrets.token_hex(4)}@example.com"
        self.password = random_password()
        self.notes: list[str] = []

    def login(self) -> str:
        tokens = hosted_ui_login(os.environ["COGNITO_DOMAIN"], os.environ["TOKEN_CLIENT_ID"],
                                 REDIRECT, self.email, self.password)
        return str(tokens["access_token"])

    def __enter__(self) -> User:
        self.cognito.admin_create_user(
            UserPoolId=self.pool, Username=self.email, MessageAction="SUPPRESS",
            UserAttributes=[{"Name": "email", "Value": self.email}, {"Name": "email_verified", "Value": "true"}])
        self.cognito.admin_set_user_password(UserPoolId=self.pool, Username=self.email,
                                             Password=self.password, Permanent=True)
        client = Client(self.base, self.certificate, self.login())
        for number in range(5):
            status, payload = client.request("POST", "/notes", json.dumps({"title": f"Eval note {number}",
                                                                           "content": "seed"}))
            if status != 201:
                raise RuntimeError(f"seeding failed with HTTP {status}")
            self.notes.append(json.loads(payload)["data"]["noteId"])
            time.sleep(0.5)
        return self

    def __exit__(self, *_: Any) -> None:
        try:
            client = Client(self.base, self.certificate, self.login())
            for note in self.notes:
                client.request("DELETE", f"/notes/{note}")
                time.sleep(0.5)
        finally:
            self.cognito.admin_delete_user(UserPoolId=self.pool, Username=self.email)


def measure(target: str, user: User, sampler: CpuSampler) -> None:
    plan = [(f"c{n:02d}", n, None) for n in LEVELS]
    plan += [(f"rate{FIXED_RATE}", FIXED_THREADS, FIXED_RATE), ("c01-again", 1, None)]
    total = 0
    for name, clients, rate in plan:
        if total > MAX_REQUESTS:
            break
        job = {"base": user.base, "certificate": user.certificate, "token": user.login(),
               "notes": user.notes, "clients": clients, "rate": rate}
        started = datetime.now(UTC)
        rows = drive(job)
        total += len(rows)
        kept = [r for r in rows if r[0] >= WARMUP]
        ok = [r for r in kept if r[2] == 200]
        per_second = collections.Counter(int(r[0]) for r in ok)
        cpu = [share for at, share in sampler.samples if job["start"] + WARMUP <= at <= job["start"] + WARMUP + MEASURED]
        summary = {
            "target": target, "run": name, "clients": clients, "fixedRate": rate,
            "model": "open (fixed arrival rate)" if rate else "closed loop",
            "windowStart": started.isoformat(timespec="seconds"),
            "windowEnd": datetime.now(UTC).isoformat(timespec="seconds"),
            "warmupSeconds": WARMUP, "measuredSeconds": MEASURED,
            "warmupRequests": len(rows) - len(kept), "requests": len(kept),
            "statusCounts": dict(collections.Counter(r[2] for r in kept)),
            "warmupStatusCounts": dict(collections.Counter(r[2] for r in rows if r[0] < WARMUP)),
            "successfulRps": round(len(ok) / MEASURED, 2),
            "latencyMs": statistics([r[3] for r in ok]),
            "latencyFromDueMs": statistics([r[4] for r in ok]),
            "latencyMsByOperation": {op: statistics([r[3] for r in ok if r[1] == op]) for op in ("get", "list", "put")},
            "successPerSecond": [per_second.get(s, 0) for s in range(WARMUP, WARMUP + MEASURED)],
            "loadGeneratorCpuBusy": round(sum(cpu) / len(cpu), 3) if cpu else None,
        }
        put(f"{target}-{name}", json.dumps(summary).encode())
        lines = "".join(f"{t},{op},{status},{ms},{due}\n" for t, op, status, ms, due in sorted(rows))
        put(f"{target}-{name}-rows", gzip.compress(lines.encode()))
        print(target, name, summary["successfulRps"], summary["latencyMs"]["median"],
              summary["statusCounts"], flush=True)
        time.sleep(15)


def stage() -> tuple[Any, dict[str, str]]:
    return boto3.client("apigateway", region_name=REGION), {"restApiId": os.environ["REST_API_ID"], "stageName": "dev"}


def throttle_now() -> tuple[float, int]:
    api, where = stage()
    settings = api.get_stage(**where)["methodSettings"]["*/*"]
    return settings["throttlingRateLimit"], settings["throttlingBurstLimit"]


def set_throttle(rate: float, burst: int) -> None:
    api, where = stage()
    api.update_stage(**where, patchOperations=[
        {"op": "replace", "path": "/*/*/throttling/rateLimit", "value": str(rate)},
        {"op": "replace", "path": "/*/*/throttling/burstLimit", "value": str(burst)}])


def restore() -> None:
    for attempt in range(60):
        try:
            if throttle_now() != ORIGINAL_THROTTLE:
                set_throttle(*ORIGINAL_THROTTLE)
            print("stage throttle:", throttle_now(), flush=True)
            return
        except Exception as error:  # noqa: BLE001 - keep trying, this must not be skipped
            print(f"restore attempt {attempt + 1} failed: {type(error).__name__}", flush=True)
            time.sleep(10)
    raise RuntimeError("the throttle could not be restored")


def run() -> None:
    if os.environ.get("CAMPAIGN") == "d":
        import campaign_d

        campaign_d.run(sys.modules[__name__])
        return
    if os.environ.get("CAMPAIGN") == "e":
        import campaign_e

        campaign_e.run(sys.modules[__name__])
        return
    sampler = CpuSampler()
    sampler.start()
    notes: dict[str, Any] = {"startedAt": datetime.now(UTC).isoformat(timespec="seconds")}
    try:
        try:
            if throttle_now() != ORIGINAL_THROTTLE:
                raise RuntimeError("unexpected throttle before the test")
            with User(os.environ["API_BASE_URL"], None) as user:
                try:
                    set_throttle(2000, 1000)
                    time.sleep(90)  # let the new setting take effect
                    measure("serverless", user, sampler)
                finally:
                    restore()
        except Exception as error:  # noqa: BLE001 - record it and still test the server
            notes["serverlessError"] = f"{type(error).__name__}: {error}"
            print("serverless part failed:", notes["serverlessError"], flush=True)
        ready = None
        for _ in range(90):
            ready = get("server-ready")
            if ready:
                break
            time.sleep(10)
        if ready is None:
            raise RuntimeError("the server did not become ready")
        server = json.loads(ready)
        with User(f"https://{server['address']}:8443", server["certificate"]) as user:
            measure("server", user, sampler)
    except Exception as error:  # noqa: BLE001
        notes["serverError"] = f"{type(error).__name__}: {error}"
        print("failed:", notes["serverError"], flush=True)
    finally:
        notes["finishedAt"] = datetime.now(UTC).isoformat(timespec="seconds")
        notes["throttleAtEnd"] = throttle_now()
        put("loadgen-cpu", json.dumps(sampler.samples).encode())
        put("done", json.dumps(notes).encode())


if __name__ == "__main__":
    {"run": run, "restore": restore}[sys.argv[1]]()
