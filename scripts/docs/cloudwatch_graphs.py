"""CloudWatch data points of campaign C for two figures of the thesis.

Read-only. CloudWatch keeps one-minute data points for 15 days, so this works only until
11 January 2027; the returned data is therefore stored in evidence/. thesis_figures.py draws it.

    python scripts/docs/cloudwatch_graphs.py
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "evidence/campaign-c-2026-12-27/cloudwatch-graphs.json"
FUNCTIONS = ("create-note", "list-notes", "get-note", "update-note", "delete-note")


# (namespace, metric, dimension name, dimension value); no dimension means the whole account
ERRORS = [("AWS/ApiGateway", "5XXError", "ApiName", "serverless-notes-dev-api")] + [
    ("AWS/Lambda", "Errors", "FunctionName", f"serverless-notes-dev-{name}") for name in FUNCTIONS
]
GRAPHS = {
    "cw-incident": ("2026-12-27T01:40:00Z", "2026-12-27T02:10:00Z", "Sum", ERRORS),
    "cw-concurrency": ("2026-12-27T02:08:00Z", "2026-12-27T02:45:00Z", "Maximum",
                       [("AWS/Lambda", "ConcurrentExecutions")]),
}


def query(number: int, stat: str, namespace: str, metric: str, *dimension: str) -> dict:
    name, value = dimension or (None, None)
    return {
        "Id": f"m{number}",
        "Label": f"{metric} {value or 'account'}",
        "MetricStat": {
            "Metric": {"Namespace": namespace, "MetricName": metric,
                       "Dimensions": [{"Name": name, "Value": value}] if name else []},
            "Period": 60,
            "Stat": stat,
        },
    }


def main() -> None:
    cloudwatch = boto3.client("cloudwatch", region_name="eu-north-1")
    stored = {}
    for name, (start, end, stat, metrics) in GRAPHS.items():
        result = cloudwatch.get_metric_data(
            MetricDataQueries=[query(i, stat, *m) for i, m in enumerate(metrics)],
            StartTime=datetime.fromisoformat(start),
            EndTime=datetime.fromisoformat(end),
            ScanBy="TimestampAscending",
        )
        stored[name] = {
            "stat": stat,
            "series": {r["Label"]: [[t.astimezone(UTC).strftime("%H:%M"), v] for t, v in zip(r["Timestamps"], r["Values"])]
                       for r in result["MetricDataResults"]},
        }
        print(name, stored[name]["series"])
    DATA.write_text(json.dumps(stored, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
