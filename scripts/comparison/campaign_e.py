"""Campaign E: the load test with realistic data, run on the load generator instance.

50 test users have 20 notes of about 1 KB each. Every request picks a note at random and is
sent with the token of its owner; updates keep the size. For each target (serverless and
server) there are three runs with 32 closed-loop clients for 120 s and three with 500
requests per second for 60 s, each after 30 s of warm-up. The order of the twelve runs is
random and follows from the stored seed. Campaigns C and D are not changed.
"""

from __future__ import annotations

import collections
import gzip
import json
import multiprocessing
import os
import random
import secrets
import statistics
import threading
import time
from datetime import UTC, datetime
from typing import Any

SEED = 20261229
USERS, NOTES_PER_USER = 50, 20
CLIENTS, RATE, RATE_THREADS = 32, 500, 256
REPEATS = 3
WARMUP = 30
MEASURED = {"c32": 120, "rate500": 60}
RAISED_THROTTLE = (5000, 2000)
MAX_REQUESTS = 1_200_000  # all runs together, cost limit
MIX = ["get", "list", "get", "put", "get", "list", "get", "put", "get", "list"]  # 50/30/20
WORDS = ("exam notes lecture cloud function table query index token user group course lab "
         "project deadline library room book page chapter summary plan bread milk apples "
         "ticket train jacket charger passport Monday Friday morning evening week").split()


def plan(seed: int) -> list[dict[str, Any]]:
    steps = [{"target": target, "mode": mode, "rep": rep}
             for target in ("serverless", "server") for mode in MEASURED
             for rep in range(1, REPEATS + 1)]
    random.Random(seed).shuffle(steps)  # noqa: S311
    return steps


def expected_requests(step: dict[str, Any]) -> int:
    """The most requests a run may send, warm-up included; the generator stops there. The
    closed-loop bounds are above the rates of campaign D (about 1070 and 560 per second)."""
    rate = RATE if step["mode"] == "rate500" else {"serverless": 1300, "server": 650}[step["target"]]
    return rate * (WARMUP + MEASURED[step["mode"]])


def note_body(number: int, revision: int) -> str:
    """Title and text of a note, always the same size; the revision changes the words."""
    rng = random.Random(number * 1000 + revision)  # noqa: S311
    text = " ".join(rng.choice(WORDS) for _ in range(250))[:980]
    return json.dumps({"title": f"Note {number:04d} revision {revision % 10}", "content": text})


def targets_of(seed: int, count: int) -> list[tuple[str, int, int]]:
    """(operation, note number, owner number) of the first `count` requests."""
    rng = random.Random(seed)  # noqa: S311
    chosen = [rng.randrange(USERS * NOTES_PER_USER) for _ in range(count)]
    return [(MIX[i % len(MIX)], note, note // NOTES_PER_USER) for i, note in enumerate(chosen)]


def name_of(step: dict[str, Any]) -> str:
    return f"{step['target']}-{step['mode']}-r{step['rep']}"


def _send(client: Any, op: str, note_id: str, token: str, body: str) -> tuple[int, int]:
    client.headers["Authorization"] = f"Bearer {token}"
    if op == "get":
        status, payload = client.request("GET", f"/notes/{note_id}")
    elif op == "list":
        status, payload = client.request("GET", "/notes?limit=20")
    else:
        status, payload = client.request("PUT", f"/notes/{note_id}", body)
    return status, len(payload)


def _process(job: dict[str, Any], number: int, processes: int, pipe: Any) -> None:
    rows: list[tuple[float, str, int, float, float, int]] = []
    lock = threading.Lock()
    duration, rate, start = WARMUP + job["measured"], job["rate"], job["start"]
    choices = targets_of(job["seed"], 100_000)
    bodies = [note_body(n, 1) for n in range(USERS * NOTES_PER_USER)]
    counter = {"next": number}

    def thread() -> None:
        client = job["client"](job["base"], job["certificate"], "")
        local = []
        while True:
            with lock:
                index = counter["next"]
                counter["next"] += processes
            if index >= job["cap"]:
                break
            if rate:
                due = start + index / rate
                if due >= start + duration:
                    break
                time.sleep(max(0.0, due - time.time()))
            else:
                due = time.time()
                if due >= start + duration:
                    break
            op, note, owner = choices[index % len(choices)]
            sent = time.time()
            status, size = _send(client, op, job["notes"][note], job["tokens"][owner], bodies[note])
            done = time.time()
            local.append((round((due if rate else done) - start, 3), op, status,
                          round((done - sent) * 1000, 2), round((done - due) * 1000, 2), size))
        with lock:
            rows.extend(local)

    total = RATE_THREADS if rate else CLIENTS
    time.sleep(max(0.0, start - time.time()))
    workers = [threading.Thread(target=thread) for _ in range(number, total, processes)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    pipe.send(rows)
    pipe.close()


def drive(job: dict[str, Any]) -> list[tuple[float, str, int, float, float, int]]:
    processes = os.cpu_count() or 1
    job["start"] = time.time() + 5  # the processes first build their request lists
    running = []
    for number in range(processes):
        here, there = multiprocessing.Pipe(duplex=False)
        child = multiprocessing.Process(target=_process, args=(job, number, processes, there))
        child.start()
        there.close()
        running.append((child, here))
    rows: list[tuple[float, str, int, float, float, int]] = []
    for child, pipe in running:
        rows += pipe.recv()
        child.join()
    return rows


def one_run(load: Any, step: dict[str, Any], target: dict[str, Any], tokens: list[str],
            sampler: Any) -> dict[str, Any]:
    measured = MEASURED[step["mode"]]
    job = {"base": target["base"], "certificate": target["certificate"], "client": load.Client,
           "notes": target["notes"], "tokens": tokens, "seed": SEED + step["rep"],
           "rate": RATE if step["mode"] == "rate500" else None, "measured": measured,
           "cap": expected_requests(step)}
    started = datetime.now(UTC)
    rows = drive(job)
    kept = [r for r in rows if r[0] >= WARMUP]
    ok = [r for r in kept if r[2] == 200]
    cpu = [share for at, share in sampler.samples
           if job["start"] + WARMUP <= at <= job["start"] + WARMUP + measured]
    last = max((r[0] + r[4 if job["rate"] else 3] / 1000 for r in kept), default=0)
    seconds = max(measured, last - WARMUP)
    first_seconds = []
    for second in range(10):
        values = [r[4] for r in rows if second <= r[0] < second + 1 and r[2] == 200]
        first_seconds.append(round(statistics.median(values), 2) if values else None)
    summary = {
        "run": name_of(step), **step,
        "windowStart": started.isoformat(timespec="seconds"),
        "windowEnd": datetime.now(UTC).isoformat(timespec="seconds"),
        "warmupSeconds": WARMUP, "measuredSeconds": measured,
        "requestCapReached": len(rows) >= job["cap"],
        "warmupRequests": len(rows) - len(kept), "requests": len(kept),
        "statusCounts": dict(collections.Counter(r[2] for r in kept)),
        "warmupStatusCounts": dict(collections.Counter(r[2] for r in rows if r[0] < WARMUP)),
        "successfulRps": round(len(ok) / seconds, 2),
        "latencyMs": load.statistics([r[3] for r in ok]),
        "latencyFromDueMs": load.statistics([r[4] for r in ok]),
        "latencyMsByOperation": {op: load.statistics([r[3] for r in ok if r[1] == op])
                                 for op in ("get", "list", "put")},
        "responseBytesByOperation": {op: load.statistics([r[5] for r in ok if r[1] == op])
                                     for op in ("get", "list", "put")},
        "medianLatencyFirstSecondsMs": first_seconds,
        "loadGeneratorCpuBusy": round(sum(cpu) / len(cpu), 3) if cpu else None,
        "loadGeneratorCpuMax": max(cpu) if cpu else None,
    }
    load.put(f"e-{summary['run']}", json.dumps(summary).encode())
    lines = "".join(f"{t},{op},{status},{ms},{due},{size}\n"
                    for t, op, status, ms, due, size in sorted(rows))
    load.put(f"e-{summary['run']}-rows", gzip.compress(lines.encode()))
    print(summary["run"], summary["successfulRps"], summary["latencyMs"]["median"],
          summary["latencyFromDueMs"]["p99"], summary["statusCounts"], flush=True)
    return summary


class TestUsers:
    """The 50 throw-away accounts; `remove` deletes their notes and then the accounts."""

    def __init__(self, load: Any) -> None:
        self.load = load
        self.pool = os.environ["USER_POOL_ID"]
        self.cognito = load.boto3.client("cognito-idp", region_name=load.REGION)
        prefix = f"eval-e-{secrets.token_hex(3)}"
        self.logins = [(f"{prefix}-{i:02d}@example.com", load.random_password())
                       for i in range(USERS)]
        self.created: list[tuple[str, str]] = []

    def create(self) -> None:
        for email, password in self.logins:
            self.cognito.admin_create_user(
                UserPoolId=self.pool, Username=email, MessageAction="SUPPRESS",
                UserAttributes=[{"Name": "email", "Value": email},
                                {"Name": "email_verified", "Value": "true"}])
            self.created.append((email, password))
            self.cognito.admin_set_user_password(UserPoolId=self.pool, Username=email,
                                                 Password=password, Permanent=True)
            time.sleep(0.1)

    def tokens(self) -> list[str]:
        result = []
        for email, password in self.created:
            tokens = self.load.hosted_ui_login(
                os.environ["COGNITO_DOMAIN"], os.environ["TOKEN_CLIENT_ID"],
                self.load.REDIRECT, email, password)
            result.append(str(tokens["access_token"]))
        return result

    def seed(self, base: str, certificate: str | None, tokens: list[str]) -> list[str]:
        """Create the 20 notes of every user and return the 1000 ids, user by user."""
        ids = []
        client = self.load.Client(base, certificate, "")
        for number in range(USERS * NOTES_PER_USER):
            client.headers["Authorization"] = f"Bearer {tokens[number // NOTES_PER_USER]}"
            status, payload = client.request("POST", "/notes", note_body(number, 0))
            if status != 201:
                raise RuntimeError(f"seeding failed with HTTP {status}")
            ids.append(json.loads(payload)["data"]["noteId"])
        return ids

    def remove(self, base: str) -> dict[str, Any]:
        """DELETE /account for every user (notes and account), then make sure by force."""
        answers: collections.Counter[int] = collections.Counter()
        notes = 0
        try:
            client = self.load.Client(base, None, "")
            for token in self.tokens():
                client.headers["Authorization"] = f"Bearer {token}"
                status, payload = client.request("DELETE", "/account")
                answers[status] += 1
                if status == 200:
                    notes += json.loads(payload)["data"]["notesDeleted"]
        finally:
            for email, _ in self.created:
                try:
                    self.cognito.admin_delete_user(UserPoolId=self.pool, Username=email)
                except self.cognito.exceptions.UserNotFoundException:
                    pass
        return {"accountAnswers": dict(answers), "notesDeleted": notes}


def run(load: Any) -> None:
    """`load` is the loadgen module (passed in: it runs as __main__ on the instance)."""
    sampler = load.CpuSampler()
    sampler.start()
    notes: dict[str, Any] = {"startedAt": datetime.now(UTC).isoformat(timespec="seconds"),
                             "seed": SEED, "users": USERS, "notesPerUser": NOTES_PER_USER,
                             "order": [name_of(s) for s in plan(SEED)], "runs": []}
    total = 0
    users = None
    try:
        if load.throttle_now() != load.ORIGINAL_THROTTLE:
            raise RuntimeError("unexpected throttle before the test")
        ready = None
        # The server checks itself on its public address, which its security group blocks, so it
        # reports ready only after about 14 minutes. Wait up to 30.
        for _ in range(180):
            ready = load.get("server-ready")
            if ready:
                break
            time.sleep(10)
        if ready is None:
            raise RuntimeError("the server did not become ready")
        server = json.loads(ready)
        users = TestUsers(load)
        users.create()
        tokens, logged_in = users.tokens(), time.time()
        targets = {"serverless": {"base": os.environ["API_BASE_URL"], "certificate": None},
                   "server": {"base": f"https://{server['address']}:8443",
                              "certificate": server["certificate"]}}
        try:
            load.set_throttle(*RAISED_THROTTLE)
            time.sleep(90)  # let the new setting take effect
            for target in targets.values():
                target["notes"] = users.seed(target["base"], target["certificate"], tokens)
            time.sleep(60)
            for step in plan(SEED):
                if total + expected_requests(step) > MAX_REQUESTS:
                    notes["stopped"] = f"request limit before {name_of(step)}"
                    break
                if time.time() - logged_in > 40 * 60:  # access tokens last 60 minutes
                    tokens, logged_in = users.tokens(), time.time()
                summary = one_run(load, step, targets[step["target"]], tokens, sampler)
                total += summary["requests"] + summary["warmupRequests"]
                notes["runs"].append(summary["run"])
                rejected = 429 in summary["statusCounts"] or 429 in summary["warmupStatusCounts"]
                time.sleep(600 if rejected else 20)
        finally:
            try:
                notes["removed"] = users.remove(os.environ["API_BASE_URL"])
            finally:
                load.restore()
    except Exception as error:  # noqa: BLE001 - record it
        notes["error"] = f"{type(error).__name__}: {error}"
        print("failed:", notes["error"], flush=True)
    finally:
        load.restore()
        notes["finishedAt"] = datetime.now(UTC).isoformat(timespec="seconds")
        notes["requestsSent"] = total
        notes["throttleAtEnd"] = load.throttle_now()
        load.put("loadgen-cpu", json.dumps(sampler.samples).encode())
        load.put("done", json.dumps(notes).encode())
