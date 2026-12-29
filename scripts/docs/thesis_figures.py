"""Charts of the thesis: vector PDF with the thesis font, drawn at their printed size.

Every chart is 5.9 inches wide (the text width), so it is included without scaling and the
font size below is the printed size. All measured values are read from evidence/.

One colour has one meaning in every figure: blue is the serverless backend, orange the server
variant, green the database, dark red an error; grey is everything else. Markers, line styles
and labels repeat the distinction, so the charts also work in black and white.

The diagrams are drawn by thesis_diagrams.py. Needs matplotlib and pdflatex:

    uv run --no-project --with matplotlib python scripts/docs/thesis_figures.py
"""

from __future__ import annotations

import csv
import gzip
import json
import statistics
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("pgf")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/thesis/figures/print"
CAMPAIGN_B = ROOT / "evidence/followup-2026-12"
CAMPAIGN_C = ROOT / "evidence/campaign-c-2026-12-27"
CAMPAIGN_D = ROOT / "evidence/campaign-d-2026-12-28"
LEVEL_RUNS = ("c01", "c02", "c04", "c08", "c16", "c32")
WIDTH = 5.9
SLESS, SERVER, DATA, ERROR = "#2a78d6", "#d9641e", "#12916a", "#a3195b"
INK, MUTED, OTHER, GRID = "#111111", "#5c6066", "#8a8f98", "#dddddd"
# White ground behind a text, so that no grid line runs through it.
BOX = {"facecolor": "white", "edgecolor": "none", "pad": 0.8}
STYLE = {
    "serverless": {"color": SLESS, "marker": "o"},
    "server": {"color": SERVER, "marker": "s"},
}

plt.rcParams.update(
    {
        "pgf.texsystem": "pdflatex",
        "pgf.rcfonts": False,
        "pgf.preamble": r"\usepackage[T1]{fontenc}\usepackage{lmodern}\pagestyle{empty}",
        "font.family": "serif",
        "font.size": 9,
        "axes.titlesize": 9,
        "axes.labelsize": 9,
        "legend.fontsize": 8.5,
        "legend.frameon": True,
        "legend.framealpha": 1,
        "legend.edgecolor": "none",
        "legend.fancybox": False,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "axes.edgecolor": MUTED,
        "axes.linewidth": 0.6,
        "xtick.color": INK,
        "ytick.color": INK,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "grid.color": GRID,
        "grid.linewidth": 0.6,
        "axes.axisbelow": True,
        "lines.linewidth": 1.3,
        "lines.markersize": 4,
    }
)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(fig, name: str) -> None:
    fig.savefig(OUT / f"{name}.pdf", metadata={"CreationDate": None})
    plt.close(fig)
    print(name)


def clients_axis(ax, levels=(1, 2, 4, 8, 16, 32)) -> None:
    ax.set_xscale("log", base=2)
    ax.set_xticks(list(levels), [str(v) for v in levels])
    ax.minorticks_off()
    ax.set_xlabel("Concurrent clients")
    ax.grid(True)


def latency_split() -> None:
    """Campaign B: where the time of one GET goes, new and reused connections."""
    runs = read(CAMPAIGN_B / "e-latency-split.json")["curlRuns"]
    new = runs["new"]["newConnection"]
    reused = runs["reused"]["reusedConnection"]["total"]
    rows = [
        ("DNS lookup", new["dns"]),
        ("TCP connection", new["tcp"]),
        ("TLS handshake", new["tls"]),
        ("request to first byte", new["requestToFirstByte"]),
        ("total, new connection", new["total"]),
        ("total, reused connection", reused),
    ]
    fig, ax = plt.subplots(figsize=(WIDTH, 2.5), layout="constrained")
    for i, (_, stats) in enumerate(rows):
        ax.barh(i, stats["median"], height=0.55, color=SLESS if i >= 4 else "#8fb8ea")
        ax.plot([stats["median"], stats["p95"]], [i, i], color=INK, linewidth=0.9)
        ax.plot([stats["p95"]], [i], "|", color=INK, markersize=8, markeredgewidth=1)
        ax.text(stats["p95"] + 5, i, f"{stats['median']:.1f} ({stats['p95']:.1f})", va="center", fontsize=8.5, bbox=BOX)
    ax.set_yticks(range(len(rows)), [name for name, _ in rows])
    ax.invert_yaxis()
    ax.axhline(3.5, color=MUTED, linewidth=0.6, linestyle=":")
    ax.set_xlim(0, 420)
    ax.set_xlabel(r"Time seen by the client (ms): bar = median, tick = 95th percentile")
    ax.grid(True, axis="x")
    save(fig, "fig-latency-split")


def memory() -> None:
    """Campaign B: GetNote at four memory sizes."""
    summary = read(CAMPAIGN_B / "f-memory.json")["summary"]
    sizes = [128, 256, 512, 1024]
    s = [summary[str(v)] for v in sizes]

    def cost(key: str, size: int, data: dict) -> float:
        # USD per million calls, compute only (the formula of the table in the thesis)
        return data[key]["mean"] / 1000 * size / 1024 * 0.0000133334 * 1e6

    fig, axes = plt.subplots(1, 3, figsize=(WIDTH, 2.4), layout="constrained")
    x = range(len(sizes))
    cold, warm, price = axes
    for key, label, style, marker in (
        ("initMs", "initialization", "--", "^"),
        ("coldDurationMs", "first call", "-", "o"),
    ):
        cold.plot(x, [d[key]["median"] for d in s], style, marker=marker, color=SLESS, label=label)
    cold.set_title("Cold start (ms)")
    cold.set_ylim(0, 600)
    cold.legend(loc="upper right")
    warm.plot(x, [d["warmDurationMs"]["median"] for d in s], "-o", color=SLESS)
    for i, d in enumerate(s):
        value = d["warmDurationMs"]["median"]
        warm.annotate(f"{value:.1f}", (i, value), textcoords="offset points", xytext=(3, 4), fontsize=8.5)
    warm.set_title("Warm call (ms)")
    warm.set_ylim(0, 34)
    for key, label, style, marker in (
        ("coldBilledMs", "cold", "-", "o"),
        ("warmBilledMs", "warm", "--", "s"),
    ):
        values = [cost(key, size, d) for size, d in zip(sizes, s)]
        print(f"  compute USD per million, {label}:", [round(v, 3) for v in values])
        price.plot(x, values, style, marker=marker, color=SLESS, label=label)
    price.set_yscale("log")
    price.set_ylim(0.02, 30)
    price.set_yticks([0.03, 0.1, 0.3, 1, 3], ["0.03", "0.1", "0.3", "1", "3"])
    price.minorticks_off()
    price.set_title("Compute cost (USD/million)")
    price.set_ylabel("logarithmic scale")
    price.legend(loc="upper left", ncols=2)
    for ax in axes:
        ax.set_xticks(list(x), [str(v) for v in sizes])
        ax.set_xlabel("Memory (MB)")
        ax.grid(True, axis="y")
    save(fig, "fig-memory")


def load() -> None:
    """Campaign B: latency and throughput from a laptop."""
    data = read(CAMPAIGN_B / "h-load.json")["levels"]
    x = [d["clients"] for d in data]
    fig, (left, right) = plt.subplots(1, 2, figsize=(WIDTH, 2.4), layout="constrained")
    for key, text, style, marker in (
        ("p99", "99th percentile", ":", "^"),
        ("p95", "95th percentile", "--", "D"),
        ("median", "median", "-", "o"),
    ):
        left.plot(x, [d["latencyMs"][key] for d in data], style, marker=marker, color=SLESS, label=text)
    left.set_ylim(0, 180)
    left.set_ylabel("Latency (ms)")
    left.legend(loc="lower center")
    right.plot(x, [d["successfulRps"] for d in data], "-o", color=SLESS)
    right.set_ylabel("Successful requests per second")
    right.set_ylim(0, 350)
    for ax in (left, right):
        clients_axis(ax)
    save(fig, "fig-load")


def server_cpu(run: dict, samples: list) -> float:
    start = datetime.fromisoformat(run["windowStart"]).timestamp() + run["warmupSeconds"]
    end = start + run["measuredSeconds"]
    values = [busy for t, busy in samples if start <= t <= end]
    return 100 * sum(values) / len(values)


def compare() -> None:
    """Campaign C: both targets under the same load, with the processor load of the server."""
    result = read(CAMPAIGN_C / "load-comparison.json")
    fig, (left, middle, right) = plt.subplots(1, 3, figsize=(WIDTH, 2.6), layout="constrained")
    for target in ("serverless", "server"):
        data = [d for d in result["runs"] if d["target"] == target and d["run"] in LEVEL_RUNS]
        x = [d["clients"] for d in data]
        style = STYLE[target]
        left.plot(x, [d["latencyMs"]["median"] for d in data], "-", **style)
        left.plot(x, [d["latencyMs"]["p95"] for d in data], "--", **style, markerfacecolor="white")
        middle.plot(x, [d["successfulRps"] for d in data], "-" if target == "serverless" else "--", **style)
        if target == "server":
            cpu = [server_cpu(d, result["serverCpu"]) for d in data]
            right.plot(x, cpu, "--", **style)
            print("  server CPU %:", [round(v) for v in cpu])
    left.set_title("Latency (ms)")
    left.set_ylim(0, 185)
    handles = [
        plt.Line2D([], [], color=SLESS, marker="o", label="serverless"),
        plt.Line2D([], [], color=SERVER, marker="s", label="server"),
    ]
    left.legend(handles=handles, loc="upper left")
    left.text(1.1, 128, "solid: median\ndashed: p95", color=MUTED, fontsize=8.5, va="top", bbox=BOX)
    middle.set_title("Requests per second")
    middle.set_ylim(0, 1150)
    middle.text(17, 940, "serverless", color=SLESS, fontsize=8.5, ha="right", bbox=BOX)
    middle.text(32, 420, "server", color=SERVER, fontsize=8.5, ha="right", bbox=BOX)
    right.set_title(r"Server processors busy (\%)")
    right.set_ylim(0, 105)
    right.axhline(20, color=MUTED, linewidth=0.8, linestyle=":")
    right.text(32, 10, r"baseline 20 \%", color=MUTED, fontsize=8.5, ha="right", bbox=BOX)
    for ax in (left, middle, right):
        clients_axis(ax)
        ax.set_xlabel("Clients")
    save(fig, "fig-compare")


def spread() -> None:
    """Campaign D: every repetition of the closed-loop runs, with the median of the three."""
    runs = read(CAMPAIGN_D / "summary.json")["runs"]
    fig, axes = plt.subplots(1, 2, figsize=(WIDTH, 2.5), layout="constrained")
    for ax, key, title in zip(axes, ("rps", "p95"), ("Requests per second", "95th percentile of latency (ms)")):
        for target, shift in (("serverless", -0.14), ("server", 0.14)):
            for i, clients in enumerate((1, 8, 32)):
                values = sorted(r[key] for r in runs if r["target"] == target and not r["rate"] and r["clients"] == clients)
                style = STYLE[target]
                ax.plot([i + shift - 0.05, i + shift, i + shift + 0.05][: len(values)], values, linestyle="", **style)
                middle = values[len(values) // 2]
                ax.plot([i + shift - 0.11, i + shift + 0.11], [middle, middle], color=style["color"], linewidth=0.9)
        ax.set_title(title)
        ax.set_xticks(range(3), ["1", "8", "32"])
        ax.set_xlabel("Clients")
        ax.set_ylim(0, None)
        ax.grid(True, axis="y")
    axes[0].legend(handles=[
        plt.Line2D([], [], color=SLESS, marker="o", linestyle="", label="serverless"),
        plt.Line2D([], [], color=SERVER, marker="s", linestyle="", label="server"),
    ], loc="upper left")
    save(fig, "fig-d-spread")


def rates() -> None:
    """Campaign D: achieved rate and 99th percentile at the fixed arrival rates."""
    runs = [r for r in read(CAMPAIGN_D / "summary.json")["runs"] if r["rate"]]
    fig, (left, right) = plt.subplots(1, 2, figsize=(WIDTH, 2.6), layout="constrained")
    for target, shift in (("serverless", -18), ("server", 18)):
        data = [r for r in runs if r["target"] == target]
        offered = sorted({r["rate"] for r in data})
        for ax, key in ((left, "rps"), (right, "p99FromDue")):
            style = STYLE[target]
            ax.plot([r["rate"] + shift for r in data], [r[key] for r in data], linestyle="", **style)
            middles = [sorted(r[key] for r in data if r["rate"] == x) for x in offered]
            ax.plot([x + shift for x in offered], [m[len(m) // 2] for m in middles], color=style["color"],
                    linestyle="-" if target == "serverless" else "--", linewidth=0.9)
    top = max(r["rate"] for r in runs)
    left.plot([0, top], [0, top], color=MUTED, linewidth=0.8, linestyle=":")
    left.set_title("Successful requests per second")
    right.set_title("99th percentile from planned time (ms)")
    right.set_yscale("log")
    right.axhline(1000, color=MUTED, linewidth=0.8, linestyle=":")
    for ax in (left, right):
        ax.set_xlabel("Offered requests per second")
        ax.set_xticks(sorted({r["rate"] for r in runs}))
        ax.grid(True)
    left.legend(handles=[
        plt.Line2D([], [], color=SLESS, marker="o", label="serverless"),
        plt.Line2D([], [], color=SERVER, marker="s", linestyle="--", label="server"),
    ], loc="upper left")
    save(fig, "fig-d-rates")


def cdf() -> None:
    """Campaign C: distribution of the latency of every measured request at 1 and 32 clients."""
    wanted = {"c01": 1, "c32": 32}
    values: dict = {}
    with gzip.open(CAMPAIGN_C / "load-comparison-requests.csv.gz", "rt", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["run"] in wanted and float(row["t"]) >= 30:
                values.setdefault((row["target"], row["run"]), []).append(float(row["ms"]))
    fig, axes = plt.subplots(1, 2, figsize=(WIDTH, 2.4), layout="constrained", sharey=True)
    for ax, (run, clients) in zip(axes, wanted.items()):
        for target, line in (("serverless", "-"), ("server", "--")):
            data = sorted(values[(target, run)])
            share = [100 * (i + 1) / len(data) for i in range(len(data))]
            step = max(1, len(data) // 1500)
            ax.plot(data[::step] + data[-1:], share[::step] + share[-1:], line, color=STYLE[target]["color"],
                    label=target)
            print(f"  {target} {run}: n={len(data)} median={data[len(data) // 2]:.2f} max={data[-1]:.0f}")
        ax.set_title(f"{clients} client" + ("s" if clients > 1 else ""))
        ax.set_xscale("log")
        ax.set_xlim(3, 1000)
        ax.set_xticks([3, 10, 30, 100, 300, 1000], ["3", "10", "30", "100", "300", "1000"])
        ax.minorticks_off()
        ax.set_xlabel("Latency (ms, logarithmic)")
        ax.set_ylim(0, 102)
        ax.set_yticks([0, 25, 50, 75, 95])
        ax.grid(True)
    axes[0].set_ylabel(r"Requests answered within (\%)")
    axes[0].legend(loc="lower right")
    save(fig, "fig-cdf")


def throttling() -> None:
    """Campaign B: 30 requests per second for 30 s, to one method and to three."""
    runs = read(CAMPAIGN_B / "g-throttling.json")["runs"]
    fig, ax = plt.subplots(figsize=(WIDTH, 2.3), layout="constrained")
    rows = [r for name in ("one method", "three methods") for r in runs if r["load"] == name]
    positions = [0, 1, 2, 3.6, 4.6, 5.6]
    for y, run in zip(positions, rows):
        ok, rejected = run["statusCounts"].get("200", 0), run["statusCounts"].get("429", 0)
        ax.barh(y, ok, color=SLESS, height=0.75)
        if rejected:
            ax.barh(y, rejected, left=ok, color="white", edgecolor=ERROR, hatch="////", height=0.75, linewidth=0.8)
        ax.text(12, y, f"{ok} accepted", color="white", va="center", fontsize=8.5)
        if rejected:
            ax.text(ok + rejected / 2, y, f"{rejected} rejected (429)", va="center", ha="center", fontsize=8.5,
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 1})
    ax.plot([320, 320], [-0.55, 2.55], color=INK, linestyle="--", linewidth=1)
    ax.text(320, -0.6, "token bucket: 20 + 30 s of 10 per second = 320", fontsize=8.5, ha="center", va="bottom", bbox=BOX)
    ax.set_yticks(positions, [f"{r['load']}, run {r['run']}" for r in rows])
    ax.set_ylim(6.1, -1.3)
    ax.set_xlim(0, 900)
    ax.set_xlabel("Requests of one run (900 sent in 30 s)")
    ax.grid(True, axis="x")
    save(fig, "fig-throttling")


def minute_of(clock: str) -> int:
    hours, minutes = clock.split(":")
    return 60 * int(hours) + int(minutes)


def clock_axis(ax, first: str, last: str, step: int) -> None:
    ticks = range(minute_of(first), minute_of(last) + 1, step)
    ax.set_xticks(list(ticks), [f"{t // 60:02d}:{t % 60:02d}" for t in ticks])
    ax.set_xlim(minute_of(first) - 0.6, minute_of(last) + 0.6)
    ax.set_xlabel("Time (UTC)")


def cloudwatch_errors() -> None:
    """Faulty deployment: errors per minute at the gateway and in the five functions."""
    series = read(CAMPAIGN_C / "cloudwatch-graphs.json")["cw-incident"]["series"]
    gateway, functions = {}, {}
    for name, points in series.items():
        target = gateway if name.startswith("5XXError") else functions
        for clock, value in points:
            target[minute_of(clock)] = target.get(minute_of(clock), 0) + value
    fig, ax = plt.subplots(figsize=(WIDTH, 2.2), layout="constrained")
    for data, shift, label, marker, face, hatch in (
        (gateway, -0.21, "server errors (5xx) at API Gateway", "s", ERROR, None),
        (functions, 0.21, "errors of the five Lambda functions", "o", "white", "////"),
    ):
        x = [t + shift for t in sorted(data)]
        y = [data[t] for t in sorted(data)]
        ax.bar(x, y, width=0.4, color=face, edgecolor=ERROR, hatch=hatch, linewidth=0.8, label=label)
        ax.plot(x, [v if v == 0 else float("nan") for v in y], marker, color=ERROR, markerfacecolor=face,
                markersize=3.5, clip_on=False, linestyle="none")
        for t, v in zip(x, y):
            if v:
                ax.text(t + (-0.05 if shift < 0 else 0.05), v + 3, f"{v:.0f}", fontsize=8.5,
                        ha="right" if shift < 0 else "left")
    clock_axis(ax, "01:45", "02:10", 5)
    ax.set_ylim(0, 135)
    ax.set_yticks([0, 25, 50, 75, 100, 125])
    ax.set_ylabel("Errors per minute")
    ax.grid(True, axis="y")
    ax.legend(loc="upper right")
    save(fig, "fig-cw-incident")


def cloudwatch_concurrency() -> None:
    """Campaign C: concurrent executions of the account, maximum of each minute."""
    series = read(CAMPAIGN_C / "cloudwatch-graphs.json")["cw-concurrency"]["series"]
    (points,) = series.values()
    x = [minute_of(clock) for clock, _ in points]
    y = [value for _, value in points]
    fig, ax = plt.subplots(figsize=(WIDTH, 2.2), layout="constrained")
    ax.plot(x, y, "-", **STYLE["serverless"])
    top = max(range(len(y)), key=y.__getitem__)
    ax.text(x[top], y[top] + 1.5, f"{y[top]:.0f}", ha="center", fontsize=8.5, bbox=BOX)
    clock_axis(ax, "02:10", "02:40", 5)
    ax.set_xlim(x[0] - 0.6, x[-1] + 0.6)
    ax.set_ylim(0, 45)
    ax.set_yticks([0, 10, 20, 30, 40])
    ax.set_ylabel("Concurrent executions")
    ax.grid(True)
    save(fig, "fig-cw-concurrency")


SCENARIOS = ("Demonstration", "Small", "Moderate")
# The estimate of the cost chapter (list prices, USD per month), one value per scenario.
COMPONENTS = (
    ("API Gateway", (0.035, 1.05, 17.50), SLESS),
    ("Lambda requests", (0.002, 0.06, 1.00), SLESS),
    ("Lambda duration", (0.001, 0.03, 0.50), SLESS),
    ("DynamoDB writes", (0.0034, 0.10, 1.68), DATA),
    ("DynamoDB reads", (0.0024, 0.07, 1.18), DATA),
    ("DynamoDB storage", (0.0005, 0.01, 0.27), DATA),
    ("CloudWatch logs", (0.005, 0.15, 2.49), OTHER),
    ("CloudWatch access logs", (0.001, 0.029, 0.476), OTHER),
    ("Alarms, custom metric", (1.60, 1.60, 1.60), OTHER),
)


def cost_components() -> None:
    fig, axes = plt.subplots(1, 3, figsize=(WIDTH, 2.6), layout="constrained", sharey=True)
    for i, (ax, name, total) in enumerate(zip(axes, SCENARIOS, (1.65, 3.10, 26.70))):
        values = [v[i] for _, v, _ in COMPONENTS]
        assert abs(sum(values) - total) < 0.02, (name, sum(values))
        ax.barh(range(len(values)), values, color=[c for _, _, c in COMPONENTS], height=0.65)
        top = max(values)
        for y, v in enumerate(values):
            text = r"$<$0.01" if v < 0.01 else f"{v:.2f}"
            ax.text(v + top * 0.03, y, text, va="center", fontsize=8.5, bbox=BOX)
        ax.set_xlim(0, top * 1.45)
        ax.set_title(f"{name}: USD {total:.2f}")
        ax.set_xlabel("USD per month")
        ax.grid(True, axis="x")
    axes[0].set_yticks(range(len(COMPONENTS)), [n for n, _, _ in COMPONENTS])
    axes[0].invert_yaxis()
    save(fig, "fig-cost-components")


def cost() -> None:
    fixed, per_million = 1.60, 4.97
    database = 0.57  # DynamoDB per million requests, paid by the server variant too
    servers = (
        ("t3.small", 0.0216 * 730 + 5.45, "-."),
        ("t4g.small", 0.0172 * 730 + 5.45, "--"),
    )
    fig, ax = plt.subplots(figsize=(WIDTH, 2.7), layout="constrained")
    xs = [0, 6]
    ax.plot(xs, [fixed + per_million * v for v in xs], "-", color=SLESS, linewidth=1.6, label="serverless estimate")
    for name, price, style in servers:
        ax.plot(xs, [price + database * v for v in xs], style, color=SERVER, label=f"server {name} with database")
        even = (price - fixed) / (per_million - database)
        total = price + database * even
        ax.plot([even], [total], "o", color=INK, markersize=4)
        ax.plot([even, even], [0, total], ":", color=MUTED, linewidth=0.8)
        side, shift = ("right", -0.08) if name == "t4g.small" else ("left", 0.08)
        ax.text(even + shift, 1.2, f"{even:.1f} million", ha=side, fontsize=8.5)
    for requests, total in ((0.01, 1.65), (0.3, 3.10), (5.0, 26.70)):
        ax.plot([requests], [total], "s", color="white", markeredgecolor=SLESS, markersize=5, zorder=5, clip_on=False)
    ax.annotate("demonstration and small", (0.3, 3.10), textcoords="offset points", xytext=(9, -5), fontsize=8.5, bbox=BOX)
    ax.annotate("moderate", (5.0, 26.70), textcoords="offset points", xytext=(-6, 6), ha="right", fontsize=8.5)
    ax.set_xlim(0, 6)
    ax.set_ylim(0, 32)
    ax.set_xlabel("Requests per month (millions)")
    ax.set_ylabel("Cost per month (USD)")
    ax.grid(True)
    ax.legend(loc="upper left")
    save(fig, "fig-cost")


def startup() -> None:
    """Median latency per second at 1500 requests per second, from the planned sending time."""
    per_run: dict[str, dict[int, list[float]]] = {}
    with gzip.open(CAMPAIGN_D / "load-requests.csv.gz", "rt") as handle:
        for row in csv.DictReader(handle):
            if row["run"].startswith("serverless-rate1500") and row["status"] == "200":
                second = int(float(row["t"]))
                if second < 10:
                    per_run.setdefault(row["run"], {}).setdefault(second, []).append(float(row["msFromDue"]))
    fig, ax = plt.subplots(figsize=(WIDTH, 2.2), layout="constrained")
    for (name, seconds), style, marker in zip(sorted(per_run.items()), ("-", "--", ":"), "os^", strict=True):
        ax.plot([s + 1 for s in sorted(seconds)], [statistics.median(seconds[s]) for s in sorted(seconds)],
                style, color=SLESS, marker=marker, label=f"run {name[-1]}")
    ax.set_xlim(0.5, 10.5)
    ax.set_xticks(range(1, 11))
    ax.set_ylim(0, 850)
    ax.set_xlabel("Second of the run")
    ax.set_ylabel("Median latency (ms)")
    ax.grid(True)
    ax.legend(loc="upper right")
    save(fig, "fig-startup")


if __name__ == "__main__":
    for draw in (latency_split, memory, load, compare, cdf, throttling, cost_components, cost,
                 cloudwatch_errors, cloudwatch_concurrency, spread, rates, startup):
        draw()
