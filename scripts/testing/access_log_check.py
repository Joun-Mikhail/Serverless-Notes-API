#!/usr/bin/env python3
"""Check what the API access log of a deployed stack holds, and the rejected-requests alarm.

    python scripts/testing/access_log_check.py --output evidence/v1.2/access-logs.json

Reads every entry of the last hours and reports the fields, the status codes and the number
of entries that hold an IP address, an e-mail address, a token or a note text of the test
scripts. No log line is written to the output, only counts and one entry without `sub`.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path

import boto3

PATTERNS = {
    "ip_address": r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])",
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "token": r"eyJ[A-Za-z0-9_-]{10,}|Bearer ",
    "note_text": r"created by live_api_tests|Live test note",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--stack-name", default="serverless-notes-dev")
    parser.add_argument("--region", default="eu-north-1")
    parser.add_argument("--hours", type=float, default=1.0)
    parser.add_argument("--output", default="evidence/v1.2/access-logs.json")
    args = parser.parse_args()
    logs = boto3.client("logs", region_name=args.region)
    group = f"/aws/apigateway/{args.stack_name}-access"
    start = int((time.time() - args.hours * 3600) * 1000)
    messages = [event["message"]
                for page in logs.get_paginator("filter_log_events").paginate(
                    logGroupName=group, startTime=start)
                for event in page["events"]]
    entries = [json.loads(m) for m in messages]
    alarm = f"{args.stack_name}-rejected-requests"
    cloudwatch = boto3.client("cloudwatch", region_name=args.region)
    history = cloudwatch.describe_alarm_history(AlarmName=alarm, MaxRecords=20)
    report = {
        "checkedAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "retentionDays": logs.describe_log_groups(
            logGroupNamePrefix=group)["logGroups"][0].get("retentionInDays"),
        "entries": len(entries),
        "fields": sorted({key for entry in entries for key in entry}),
        "bytesPerEntry": round(sum(len(m) for m in messages) / max(len(messages), 1)),
        "status": dict(sorted(collections.Counter(e["status"] for e in entries).items())),
        "errorTypes": dict(collections.Counter(e["errorType"] for e in entries)),
        "entriesMatching": {name: sum(bool(re.search(p, m)) for m in messages)
                            for name, p in PATTERNS.items()},
        "example429": next(({**e, "sub": "<sub>"} for e in entries if e["status"] == 429), None),
        "alarmState": cloudwatch.describe_alarms(AlarmNames=[alarm])["MetricAlarms"][0]["StateValue"],
        "alarmHistory": [{"at": h["Timestamp"].astimezone(UTC).isoformat(timespec="seconds"),
                          "type": h["HistoryItemType"], "summary": h["HistorySummary"]}
                         for h in history["AlarmHistoryItems"]
                         if h["HistoryItemType"] in ("StateUpdate", "Action")],
    }
    text = json.dumps(report, indent=2)
    text = re.sub(r"(?<!\d)\d{12}(?!\d)", "<account-id>", text)
    Path(args.output).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
