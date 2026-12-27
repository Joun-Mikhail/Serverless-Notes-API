"""Recompute every run of campaign D from the raw request rows and add median and range of the
three repetitions. Fails if a value differs from the summary written on the load generator.

    python scripts/comparison/summarize_d.py
"""

from __future__ import annotations

import collections
import gzip
import json
import statistics
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[2] / "evidence" / "campaign-d-2026-12-28"


def percentile(ordered: list[float], q: float) -> float:
    """Nearest rank, as in loadgen.py."""
    return ordered[min(len(ordered) - 1, max(0, round(q * len(ordered)) - 1))]


def one(summary: dict[str, Any], rows: list[tuple[float, int, float, float]]) -> dict[str, Any]:
    warmup, measured = summary["warmupSeconds"], summary["measuredSeconds"]
    kept = [r for r in rows if r[0] >= warmup]
    ok = [r for r in kept if r[1] == 200]
    ms, due = sorted(r[2] for r in ok), sorted(r[3] for r in ok)
    last = max((r[0] + r[3 if summary["rate"] else 2] / 1000 for r in kept), default=0)
    counts = collections.Counter(r[1] for r in kept)
    result = {
        "run": summary["run"], "target": summary["target"], "clients": summary["clients"],
        "rate": summary["rate"], "rep": summary["rep"], "requests": len(kept),
        "statusCounts": {str(k): v for k, v in sorted(counts.items())},
        "failedPercent": round(100 * (len(kept) - len(ok)) / len(kept), 3),
        "rps": round(len(ok) / max(measured, last - warmup), 1),
        "median": percentile(ms, 0.5), "p95": percentile(ms, 0.95), "p99": percentile(ms, 0.99),
        "p99FromDue": percentile(due, 0.99),
        "cpu": summary["loadGeneratorCpuBusy"], "cpuMax": summary["loadGeneratorCpuMax"],
    }
    assert result["requests"] == summary["requests"], summary["run"]
    assert result["median"] == summary["latencyMs"]["median"], summary["run"]
    assert result["p99FromDue"] == summary["latencyFromDueMs"]["p99"], summary["run"]
    assert abs(result["rps"] - summary["successfulRps"]) < 0.1, summary["run"]
    return result


def main() -> None:
    data = json.loads((OUT / "load.json").read_text())
    rows: dict[str, list[tuple[float, int, float, float]]] = collections.defaultdict(list)
    with gzip.open(OUT / "load-requests.csv.gz", "rt") as handle:
        next(handle)
        for line in handle:
            run, t, _, status, ms, due = line.strip().split(",")
            rows[run].append((float(t), int(status), float(ms), float(due)))
    runs = [one(s, rows[s["run"]]) for s in data["runs"]]
    groups: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for run in runs:
        groups[run["run"].rsplit("-", 1)[0]].append(run)
    table = {
        name: {
            key: {"median": statistics.median(r[key] for r in group),
                  "min": min(r[key] for r in group), "max": max(r[key] for r in group)}
            for key in ("rps", "median", "p95", "p99", "p99FromDue", "failedPercent", "cpu")
        } | {"runs": len(group)}
        for name, group in groups.items()
    }
    (OUT / "summary.json").write_text(json.dumps({"runs": runs, "groups": table}, indent=1) + "\n")
    for r in runs:
        print(f"{r['run']:22} rps {r['rps']:7} med {r['median']:7} p95 {r['p95']:7} p99due {r['p99FromDue']:8} "
              f"fail% {r['failedPercent']:6} cpu {r['cpu']}/{r['cpuMax']} {r['statusCounts']}")
    for name, group in table.items():
        print(f"{name:18} n={group['runs']} " + "  ".join(
            f"{k} {v['median']} [{v['min']}-{v['max']}]" for k, v in group.items() if k != "runs"))
    print("total requests", sum(len(v) for v in rows.values()))


if __name__ == "__main__":
    main()
