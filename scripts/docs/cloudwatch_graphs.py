"""Graphs of campaign C drawn by CloudWatch itself (GetMetricWidgetImage), with their data.

Read-only. CloudWatch keeps one-minute data points for 15 days, so this works only until
11 January 2027; the returned data is therefore stored next to the images.

    python scripts/docs/cloudwatch_graphs.py
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / "docs/thesis/figures/print"
DATA = ROOT / "evidence/campaign-c-2026-12-27/cloudwatch-graphs.json"
FUNCTIONS = ("create-note", "list-notes", "get-note", "update-note", "delete-note")


def lambda_errors() -> list:
    hidden = [
        ["AWS/Lambda", "Errors", "FunctionName", f"serverless-notes-dev-{name}", {"id": f"e{i}", "visible": False}]
        for i, name in enumerate(FUNCTIONS)
    ]
    total = {"expression": "FILL(SUM([e0,e1,e2,e3,e4]), 0)", "id": "total", "color": "#a3195b",
             "label": "Lambda Errors, five functions"}
    return hidden + [[total]]


GRAPHS = {
    "cw-incident": {
        "start": "2026-12-27T01:45:00Z",
        "end": "2026-12-27T02:00:00Z",
        "stat": "Sum",
        "title": "Errors per minute, faulty deployment (UTC)",
        "metrics": [
            ["AWS/ApiGateway", "5XXError", "ApiName", "serverless-notes-dev-api", "Stage", "dev",
             {"id": "gw", "visible": False}],
            [{"expression": "FILL(gw, 0)", "id": "gw0", "label": "API Gateway 5XXError", "color": "#2a78d6"}],
            *lambda_errors(),
        ],
    },
    "cw-concurrency": {
        "start": "2026-12-27T02:08:00Z",
        "end": "2026-12-27T02:45:00Z",
        "stat": "Maximum",
        "title": "Concurrent executions, load test (UTC)",
        "metrics": [["AWS/Lambda", "ConcurrentExecutions",
                     {"label": "ConcurrentExecutions, maximum per minute", "color": "#2a78d6"}]],
    },
}


def main() -> None:
    cloudwatch = boto3.client("cloudwatch", region_name="eu-north-1")
    stored = {}
    for name, graph in GRAPHS.items():
        widget = {
            **graph, "width": 620, "height": 260, "period": 60, "view": "timeSeries", "stacked": False,
            "region": "eu-north-1", "timezone": "+0000",
            "yAxis": {"left": {"min": 0, "showUnits": False}},
        }
        image = cloudwatch.get_metric_widget_image(MetricWidget=json.dumps(widget))["MetricWidgetImage"]
        (IMAGES / f"{name}.png").write_bytes(image)
        queries = []
        for metric in graph["metrics"]:
            if "expression" in metric[0]:
                continue
            options = metric[-1]
            dims = metric[2:-1]
            queries.append({
                "Id": options.get("id", "m"),
                "Label": metric[1] + (f" {dims[1]}" if dims else " account"),
                "MetricStat": {
                    "Metric": {"Namespace": metric[0], "MetricName": metric[1],
                               "Dimensions": [{"Name": a, "Value": b} for a, b in zip(dims[::2], dims[1::2])]},
                    "Period": 60,
                    "Stat": graph["stat"],
                },
            })
        result = cloudwatch.get_metric_data(
            MetricDataQueries=queries,
            StartTime=datetime.fromisoformat(graph["start"]),
            EndTime=datetime.fromisoformat(graph["end"]),
            ScanBy="TimestampAscending",
        )
        stored[name] = {
            "stat": graph["stat"],
            "series": {r["Label"]: [[t.astimezone(timezone.utc).strftime("%H:%M"), v] for t, v in zip(r["Timestamps"], r["Values"])]
                       for r in result["MetricDataResults"]},
        }
        print(name, stored[name]["series"])
    DATA.write_text(json.dumps(stored, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
