"""Campaign D: repeated runs and fixed arrival rates, run on the load generator instance.

Closed loop: 1, 8 and 32 clients, three runs each, serverless and server taking turns.
Fixed arrival rates: 250, 500, 1000 and 1500 requests per second (serverless), 250 and 500
(server), three runs each. A target gets no higher or further rate after a run in which more
than 1 % of the requests failed or the 99th percentile, counted from the planned sending time,
was above 1 s. After a run with rejected requests the test waits 10 minutes.
Every run is stored in the temporary table, outside the instance, as soon as it ends.
"""

from __future__ import annotations

import collections
import gzip
import json
import os
import time
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any

CLIENTS = (1, 8, 32)
RATES = {"serverless": (250, 500, 1000, 1500), "server": (250, 500)}
REPEATS = 3
WARMUP = 30
MEASURED = {"closed": 120, "rate": 60}
THREADS = 256  # sending threads of a fixed-rate run
RAISED_THROTTLE = (5000, 2000)
MAX_REQUESTS = 2_000_000  # all runs together, cost limit


def closed_plan() -> list[dict[str, Any]]:
    plan = []
    for rep in range(1, REPEATS + 1):
        order = ("serverless", "server") if rep % 2 else ("server", "serverless")
        for clients in CLIENTS:
            plan += [{"target": t, "clients": clients, "rate": None, "rep": rep} for t in order]
    return plan


def rate_plan() -> list[dict[str, Any]]:
    return [
        {"target": target, "clients": THREADS, "rate": rate, "rep": rep}
        for rate in RATES["serverless"]
        for rep in range(1, REPEATS + 1)
        for target in ("serverless", "server")
        if rate in RATES[target]
    ]


def selected(plan: list[dict[str, Any]], only: str) -> list[dict[str, Any]]:
    """The runs named in `only` (comma separated), to add missing repetitions; else all."""
    return [p for p in plan if name_of(p) in only.split(",")] if only else plan


def too_slow_or_failing(summary: dict[str, Any]) -> bool:
    counts = summary["statusCounts"]
    failed = summary["requests"] - counts.get(200, counts.get("200", 0))
    p99 = summary["latencyFromDueMs"]["p99"]
    return failed > 0.01 * summary["requests"] or p99 is None or p99 > 1000


def name_of(step: dict[str, Any]) -> str:
    level = f"rate{step['rate']}" if step["rate"] else f"c{step['clients']:02d}"
    return f"{step['target']}-{level}-r{step['rep']}"


def one_run(load: Any, step: dict[str, Any], user: Any, sampler: Any) -> dict[str, Any]:
    measured = MEASURED["rate" if step["rate"] else "closed"]
    load.WARMUP, load.MEASURED, load.FIXED_THREADS = WARMUP, measured, THREADS
    job = {"base": user.base, "certificate": user.certificate, "token": user.login(),
           "notes": user.notes, "clients": step["clients"], "rate": step["rate"]}
    started = datetime.now(UTC)
    rows = load.drive(job)
    kept = [r for r in rows if r[0] >= WARMUP]
    ok = [r for r in kept if r[2] == 200]
    cpu = [share for at, share in sampler.samples
           if job["start"] + WARMUP <= at <= job["start"] + WARMUP + measured]
    # Requests of a fixed-rate run are dated by their planned time; a slow target finishes the
    # planned number later, so the rate that was reached is counted over the real duration.
    last = max((r[0] + r[4 if step["rate"] else 3] / 1000 for r in kept), default=0)
    seconds = max(measured, last - WARMUP)
    summary = {
        "run": name_of(step), **step,
        "windowStart": started.isoformat(timespec="seconds"),
        "windowEnd": datetime.now(UTC).isoformat(timespec="seconds"),
        "warmupSeconds": WARMUP, "measuredSeconds": measured,
        "warmupRequests": len(rows) - len(kept), "requests": len(kept),
        "statusCounts": dict(collections.Counter(r[2] for r in kept)),
        "warmupStatusCounts": dict(collections.Counter(r[2] for r in rows if r[0] < WARMUP)),
        "successfulRps": round(len(ok) / seconds, 2),
        "latencyMs": load.statistics([r[3] for r in ok]),
        "latencyFromDueMs": load.statistics([r[4] for r in ok]),
        "loadGeneratorCpuBusy": round(sum(cpu) / len(cpu), 3) if cpu else None,
        "loadGeneratorCpuMax": max(cpu) if cpu else None,
    }
    load.put(f"d-{summary['run']}", json.dumps(summary).encode())
    lines = "".join(f"{t},{op},{status},{ms},{due}\n" for t, op, status, ms, due in sorted(rows))
    load.put(f"d-{summary['run']}-rows", gzip.compress(lines.encode()))
    print(summary["run"], summary["successfulRps"], summary["latencyMs"]["median"],
          summary["latencyFromDueMs"]["p99"], summary["statusCounts"], flush=True)
    return summary


def run(load: Any) -> None:
    """`load` is the loadgen module (passed in: it runs as __main__ on the instance)."""
    sampler = load.CpuSampler()
    sampler.start()
    notes: dict[str, Any] = {"startedAt": datetime.now(UTC).isoformat(timespec="seconds"),
                             "runs": [], "stopped": {}}
    total = 0
    only = os.environ.get("ONLY", "")
    if only:  # keep the runs that are already stored (serverless runs only, no server)
        notes["runs"] = json.loads(load.get("done"))["runs"]
    try:
        if load.throttle_now() != load.ORIGINAL_THROTTLE:
            raise RuntimeError("unexpected throttle before the test")
        ready = None
        for _ in range(0 if only else 90):
            ready = load.get("server-ready")
            if ready:
                break
            time.sleep(10)
        if ready is None and not only:
            raise RuntimeError("the server did not become ready")
        server = json.loads(ready) if ready else None
        other = load.User(f"https://{server['address']}:8443", server["certificate"]) if server else nullcontext()
        with load.User(os.environ["API_BASE_URL"], None) as serverless_user, other as server_user:
            users = {"serverless": serverless_user, "server": server_user}
            try:
                load.set_throttle(*RAISED_THROTTLE)
                time.sleep(90)  # let the new setting take effect
                for step in selected(closed_plan() + rate_plan(), only):
                    if step["rate"] and step["target"] in notes["stopped"]:
                        continue
                    if total > MAX_REQUESTS:
                        notes["stopped"]["cost limit"] = name_of(step)
                        break
                    summary = one_run(load, step, users[step["target"]], sampler)
                    total += summary["requests"] + summary["warmupRequests"]
                    notes["runs"].append(summary["run"])
                    if step["rate"] and too_slow_or_failing(summary):
                        notes["stopped"][step["target"]] = summary["run"]
                    rejected = 429 in summary["statusCounts"] or 429 in summary["warmupStatusCounts"]
                    time.sleep(600 if rejected else 10)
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
