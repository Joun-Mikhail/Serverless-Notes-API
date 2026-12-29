#!/usr/bin/env python3
"""Compare the billed API Gateway requests with what the gateway counted.

    python scripts/costs/billed_requests.py evidence/aws/billed-requests-2026-12-29.json

Uses the stored Cost Explorer answer (no new paid query), the gateway's Count and 4XXError
metrics and the stored results of the throttle and load tests of 26 December 2026.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
DAYS = (("2026-12-26",), ("2026-12-27", "2026-12-28"))  # 27 and 28 together: one test spans them


def read(path: str) -> dict:
    return json.loads((ROOT / path).read_text())


def billed() -> dict[str, float]:
    result = {}
    for day in read("evidence/aws/cost-explorer-2026-12-29.json")["ResultsByTime"]:
        for group in day["Groups"]:
            if group["Keys"] == ["Amazon API Gateway", "Usage"]:
                result[day["TimePeriod"]["Start"]] = float(group["Metrics"]["UsageQuantity"]["Amount"])
    return result


def metric(name: str) -> dict[str, int]:
    points = boto3.client("cloudwatch", region_name="eu-north-1").get_metric_statistics(
        Namespace="AWS/ApiGateway", MetricName=name, Period=86400, Statistics=["Sum"],
        Dimensions=[{"Name": "ApiName", "Value": "serverless-notes-dev-api"},
                    {"Name": "Stage", "Value": "dev"}],
        StartTime=datetime(2026, 12, 26, tzinfo=UTC), EndTime=datetime(2026, 12, 29, tzinfo=UTC))
    return {p["Timestamp"].date().isoformat(): int(p["Sum"]) for p in points["Datapoints"]}


def main() -> None:
    bill, count, errors = billed(), metric("Count"), metric("4XXError")
    throttling = read("evidence/followup-2026-12/g-throttling.json")["runs"]
    load = read("evidence/followup-2026-12/h-load.json")["levels"]
    rows = [{"days": list(days),
             "billedRequests": round(sum(bill[d] for d in days)),
             "gatewayCount": sum(count[d] for d in days),
             "gateway4xx": sum(errors[d] for d in days)} for days in DAYS]
    for row in rows:
        row["countedButNotBilled"] = row["gatewayCount"] - row["billedRequests"]
    throttled = sum(r["statusCounts"].get("429", 0) for r in throttling) + sum(
        level.get(key, {}).get("429", 0) for level in load
        for key in ("statusCounts", "warmupStatusCounts"))
    result = {"checkedAt": datetime.now(UTC).isoformat(timespec="seconds"), "days": rows,
              "responses429InTheTestsOf26December": throttled}
    Path(sys.argv[1]).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
