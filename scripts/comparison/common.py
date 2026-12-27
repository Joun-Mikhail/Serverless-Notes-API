"""Shared by the load generator and the server instance: settings, the temporary table as a
result store, and CPU sampling. All settings come from environment variables."""

from __future__ import annotations

import os
import threading
import time
from typing import Any

import boto3

REGION = "eu-north-1"
CHUNK = 350_000  # bytes per item, below DynamoDB's item limit


def table() -> Any:
    return boto3.resource("dynamodb", region_name=REGION).Table(os.environ["NOTES_TABLE_NAME"])


def put(name: str, data: bytes) -> None:
    """Store `data` under `name`, split into items. Result items have no userId, so they are
    not in the byUser index and no request of the test can reach them."""
    store = table()
    parts = [data[i : i + CHUNK] for i in range(0, len(data), CHUNK)] or [b""]
    for number, part in enumerate(parts):
        store.put_item(Item={"noteId": f"result#{name}#{number}", "data": part, "parts": len(parts)})


def get(name: str) -> bytes | None:
    store = table()
    first = store.get_item(Key={"noteId": f"result#{name}#0"}, ConsistentRead=True).get("Item")
    if first is None:
        return None
    parts = [bytes(first["data"])]
    for number in range(1, int(first["parts"])):
        item = store.get_item(Key={"noteId": f"result#{name}#{number}"}, ConsistentRead=True)["Item"]
        parts.append(bytes(item["data"]))
    return b"".join(parts)


def _cpu_times() -> tuple[int, int]:
    with open("/proc/stat") as handle:
        values = [int(v) for v in handle.readline().split()[1:9]]
    return sum(values) - values[3] - values[4], sum(values)


class CpuSampler(threading.Thread):
    """Busy share of all CPUs of the machine, once a second: (epoch second, 0..1)."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.samples: list[tuple[float, float]] = []

    def run(self) -> None:
        busy, total = _cpu_times()
        while True:
            time.sleep(1)
            busy_now, total_now = _cpu_times()
            share = (busy_now - busy) / max(1, total_now - total)
            self.samples.append((round(time.time(), 1), round(share, 4)))
            busy, total = busy_now, total_now
