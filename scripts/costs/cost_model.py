#!/usr/bin/env python3
"""Monthly cost of the serverless backend and of one always-on server, at list prices.

    python scripts/costs/cost_model.py evidence/aws/prices-2026-12-29.json \
        evidence/campaign-e-2026-12-29/load.json evidence/aws/cost-model.json

Every cost figure of the thesis comes from the output of this script. 1 GB is 10^9 bytes.

    C = R (p_api + p_req + t m p_gbs) + W p_w + Q p_r + S p_s + R b_log p_log
        + R b_out p_out + A p_a + p_m + max(0, U - 10,000) p_u

R requests, t billed seconds, m memory in GB, W and Q write and read units, S stored GB,
b_log and b_out bytes of log and response per request, A alarm metrics, U monthly users.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

MIX = {"list": 0.50, "get": 0.25, "create": 0.10, "update": 0.10, "delete": 0.05}
BILLED_SECONDS, MEMORY_GB = 0.030, 0.25
# A note has about 1 KB of title and text. With its other attributes the item is about 1.25 KB.
ITEM_BYTES, NOTES_PER_PAGE = 1250, 20
APP_LOG_BYTES, ACCESS_LOG_BYTES, RETENTION_DAYS = 900, 189, 14
ALARM_METRICS, CUSTOM_METRICS = 14, 1
COGNITO_FREE_USERS, COGNITO_USD_PER_USER = 10_000, 0.0055  # pricing page, not in the Price List API
HOURS, DISK_GB, GB = 730, 20, 1e9
SCENARIOS = {"Demonstration": (10_000, 5, 0.001), "Small": (300_000, 200, 0.02),
             "Moderate": (5_000_000, 5_000, 1.0)}
SERVERS = ("t4g.nano", "t4g.small", "t3.small", "t4g.medium", "m7g.large")


def ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def dynamo_units() -> tuple[float, float]:
    """(write units, read units) per request of the mix."""
    per_write = 2 * ceil_div(ITEM_BYTES, 1024)  # the table and the index, which copies the item
    writes = (MIX["create"] + MIX["update"] + MIX["delete"]) * per_write
    get = ceil_div(ITEM_BYTES, 4096)  # strongly consistent
    page = ceil_div(NOTES_PER_PAGE * ITEM_BYTES, 4096) / 2  # eventually consistent
    return writes, MIX["get"] * get + MIX["list"] * page


def serverless(prices: dict[str, Any], requests: float, users: int, stored_gb: float,
               bytes_of: dict[str, float]) -> dict[str, float]:
    p = {name: value["usd"] for name, value in prices.items()}
    writes, reads = dynamo_units()
    log_gb = requests * (APP_LOG_BYTES + ACCESS_LOG_BYTES) / GB
    response = sum(share * bytes_of[op] for op, share in MIX.items())
    return {
        "API Gateway": requests * p["restRequest"],
        "Lambda requests": requests * p["lambdaRequest"],
        "Lambda duration": requests * BILLED_SECONDS * MEMORY_GB * p["lambdaGbSecond"],
        "DynamoDB writes": requests * writes * p["dynamoWrite"],
        "DynamoDB reads": requests * reads * p["dynamoRead"],
        "DynamoDB storage": stored_gb * p["dynamoStorage"],
        "CloudWatch logs": log_gb * (p["logIngestion"] + p["logStorage"] * RETENTION_DAYS / 30),
        "Data transfer": requests * response / GB * p["transferOut"],
        "Alarms and custom metric": (ALARM_METRICS * p["alarmMetric"]
                                     + CUSTOM_METRICS * p["customMetric"]),
        "Cognito": max(0, users - COGNITO_FREE_USERS) * COGNITO_USD_PER_USER,
    }


def server_fixed(prices: dict[str, Any], kind: str) -> float:
    """One instance for a month with its disk and public address."""
    return (prices[kind]["usd"] * HOURS + prices["gp3Storage"]["usd"] * DISK_GB
            + prices["publicIpv4"]["usd"] * HOURS)


def break_even(server_fixed: float, fixed: float, per_million: float,
               server_per_million: float) -> float:
    """Requests per month, in millions, at which both cost the same."""
    return (server_fixed - fixed) / (per_million - server_per_million)


def response_bytes(load: dict[str, Any]) -> dict[str, float]:
    """Median response body per operation, over the serverless runs of campaign E."""
    runs = [r["responseBytesByOperation"] for r in load["runs"] if r["target"] == "serverless"]
    sizes = {op: median(r[op]["median"] for r in runs) for op in ("get", "list", "put")}
    # create and update answer with the note, like get; delete answers with its id only
    return {"get": sizes["get"], "list": sizes["list"], "create": sizes["put"],
            "update": sizes["put"], "delete": 60}


def model(prices: dict[str, Any], load: dict[str, Any]) -> dict[str, Any]:
    p = {name: value["usd"] for name, value in prices.items()}
    sizes = response_bytes(load)
    scenarios = {}
    for name, (requests, users, stored) in SCENARIOS.items():
        parts = serverless(prices, requests, users, stored, sizes)
        scenarios[name] = {
            "requests": requests, "users": users, "storedGb": stored, "parts": parts,
            "total": sum(parts.values()),
            "cognitoWithoutFreeAllowance": users * COGNITO_USD_PER_USER,
        }
    one = serverless(prices, 1_000_000, 0, 0, sizes)
    fixed = one["Alarms and custom metric"]
    per_million = sum(one.values()) - fixed
    writes, reads = dynamo_units()
    database = (writes * p["dynamoWrite"] + reads * p["dynamoRead"]) * 1e6
    server_per_million = database + one["Data transfer"]
    servers = {
        kind: {"hourly": p[kind], "perMonth": server_fixed(prices, kind),
               "breakEvenMillions": break_even(server_fixed(prices, kind), fixed, per_million,
                                               server_per_million)}
        for kind in SERVERS
    }
    month_seconds = HOURS * 3600
    steady = 100 * month_seconds  # 100 requests per second
    flood = 50 * month_seconds  # five methods at 10 requests per second each
    long_list = 1_000_000  # bytes of a list of 100 long notes (DynamoDB page limit: 1 MB)
    burst = {  # t4g.small above its baseline of 20 % per vCPU, USD 0.04 per vCPU hour
        "at100PerSecond": (0.39 - 0.20) * 2 * HOURS * 0.04, "atFullLoad": (1.0 - 0.20) * 2 * HOURS * 0.04}
    long_parts = {
        "API Gateway": 1e6 * p["restRequest"], "Lambda requests": 1e6 * p["lambdaRequest"],
        "Lambda duration": 1e6 * 0.100 * MEMORY_GB * p["lambdaGbSecond"],
        "DynamoDB reads": 1e6 * ceil_div(long_list, 4096) / 2 * p["dynamoRead"],
        "CloudWatch logs": 1e6 * (APP_LOG_BYTES + ACCESS_LOG_BYTES) / GB * p["logIngestion"],
        "Data transfer": 1e6 * long_list / GB * p["transferOut"],
    }
    return {
        "responseBytes": sizes, "dynamoUnitsPerRequest": {"write": writes, "read": reads},
        "scenarios": scenarios, "fixedPerMonth": fixed, "perMillionRequests": per_million,
        "serverDatabasePerMillion": database, "transferPerMillion": one["Data transfer"],
        "servers": servers,
        "steady100PerSecond": {
            "requests": steady,
            "serverless": sum(serverless(prices, steady, 0, 0, sizes).values()),
            "serverlessLogs": serverless(prices, steady, 0, 0, sizes)["CloudWatch logs"],
            "transfer": one["Data transfer"] * steady / 1e6,
            "t4gSmallServer": (servers["t4g.small"]["perMonth"] + server_per_million * steady / 1e6
                               + burst["at100PerSecond"]),
        },
        "serverCpuCredits": burst,
        "floodWithValidToken": {"requests": flood,
                                "usd": sum(serverless(prices, flood, 0, 0, sizes).values())},
        "floodOfRejected": {
            "requestsPerSecond": 10_000,
            "logGb": 10_000 * month_seconds * ACCESS_LOG_BYTES / GB,
            "usd": 10_000 * month_seconds * ACCESS_LOG_BYTES / GB * p["logIngestion"]},
        "longListsPerMillion": {"parts": long_parts, "total": sum(long_parts.values())},
        "httpApiSavingPerMonthModerate": 5_000_000 * (p["restRequest"] - p["httpRequest"]),
        "restShareModerate": (scenarios["Moderate"]["parts"]["API Gateway"]
                              / scenarios["Moderate"]["total"]),
    }


def main() -> None:
    prices = json.loads(Path(sys.argv[1]).read_text())["prices"]
    load = json.loads(Path(sys.argv[2]).read_text())
    result = {"calculatedAt": datetime.now(UTC).isoformat(timespec="seconds"),
              "prices": sys.argv[1], "responseSizes": sys.argv[2], **model(prices, load)}
    Path(sys.argv[3]).write_text(json.dumps(result, indent=1) + "\n")
    for name, scenario in result["scenarios"].items():
        print(f"{name}: USD {scenario['total']:.2f}")
    for name, value in result.items():
        if name not in ("scenarios",):
            print(name, value)


if __name__ == "__main__":
    main()
