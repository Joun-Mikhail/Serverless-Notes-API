"""Export Lambda and DynamoDB metrics for the serverless runs of a stored load test.

Run it while the log groups still hold the logs (14 days):
    python scripts/comparison/export_lambda_metrics.py evidence/campaign-d-2026-12-28
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "testing"))
from followup_evaluation import REGION, REPORTS, STACK, insights, now, parse_time  # noqa: E402

TABLE = f"{STACK}-notes"
cloudwatch = boto3.client("cloudwatch", region_name=REGION)


def minutes(namespace: str, name: str, dimensions: dict[str, str], start: datetime, end: datetime,
            statistic: str) -> list[float]:
    """One value per minute. The period must be 60 s, or neighboring runs are mixed in."""
    points = cloudwatch.get_metric_statistics(
        Namespace=namespace, MetricName=name, StartTime=start, EndTime=end, Period=60,
        Statistics=[statistic], Dimensions=[{"Name": k, "Value": v} for k, v in dimensions.items()])
    return [p[statistic] for p in points["Datapoints"]]


def export(run: dict[str, Any]) -> dict[str, Any]:
    start, end = parse_time(run["windowStart"]), parse_time(run["windowEnd"])
    rows = insights(start, end, REPORTS)
    for row in rows:
        row["@log"] = row["@log"].split(":", 1)[-1]
    # CloudWatch metrics are per minute, so these windows are rounded out to whole minutes.
    first = start.replace(second=0, microsecond=0)
    last = end.replace(second=0, microsecond=0) + timedelta(minutes=1)
    table = {"TableName": TABLE}
    dynamo = {}
    for name in ("ReadThrottleEvents", "WriteThrottleEvents"):
        dynamo[f"table{name}"] = sum(minutes("AWS/DynamoDB", name, table, first, last, "Sum"))
        dynamo[f"index{name}"] = sum(minutes(
            "AWS/DynamoDB", name, table | {"GlobalSecondaryIndexName": "byUser"}, first, last, "Sum"))
    concurrency = minutes("AWS/Lambda", "ConcurrentExecutions", {}, first, last, "Maximum")
    return {
        "run": run["run"], "windowStart": run["windowStart"], "windowEnd": run["windowEnd"],
        "lambda": rows,
        "accountMaxConcurrentExecutions": max(concurrency, default=None),
        "accountLambdaThrottles": sum(minutes("AWS/Lambda", "Throttles", {}, first, last, "Sum")),
        "dynamoDbThrottleEvents": dynamo,
    }


def main() -> None:
    folder = Path(sys.argv[1])
    runs = json.loads((folder / "load.json").read_text())["runs"]
    load = [export(run) for run in runs if run["target"] == "serverless"]
    note = ("Lambda values come from the REPORT lines inside each run window. Concurrency and throttle "
            "metrics are per minute, so a neighboring run can fall into the same minute.")
    (folder / "lambda-metrics.json").write_text(
        json.dumps({"runAt": now(), "note": note, "load": load}, indent=1) + "\n")
    print(f"wrote {len(load)} runs")


if __name__ == "__main__":
    main()
