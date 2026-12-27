"""Vector figures of the thesis, drawn at their printed size.

Every figure is 5.9 inches wide (the text width), so it is included without scaling and the
font size below is the printed size. Charts read the measured data from evidence/.

    uv run --no-project --with matplotlib python scripts/docs/thesis_figures.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/thesis/figures/print"
LEVEL_RUNS = ("c01", "c02", "c04", "c08", "c16", "c32")
WIDTH = 5.9
FONT = 9
INK, GREY, FILL = "#111111", "#666666", "#eef1f5"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": FONT,
        "pdf.fonttype": 42,
        "axes.titlesize": FONT,
        "axes.labelsize": FONT,
        "legend.fontsize": 8.5,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
    }
)


# --- diagram helpers (coordinates are inches) ----------------------------------------------
def canvas(height: float):
    fig = plt.figure(figsize=(WIDTH, height))
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, WIDTH)
    ax.set_ylim(0, height)
    ax.axis("off")
    return fig, ax


def box(ax, x, y, w, h, text, fill=FILL, size=FONT):
    ax.add_patch(
        FancyBboxPatch(
            (x - w / 2, y - h / 2),
            w,
            h,
            boxstyle="round,pad=0,rounding_size=0.06",
            linewidth=0.9,
            edgecolor=INK,
            facecolor=fill,
            zorder=2,
        )
    )
    ax.text(
        x,
        y,
        text,
        ha="center",
        va="center",
        fontsize=size,
        color=INK,
        zorder=3,
        linespacing=1.25,
    )


def arrow(ax, start, end, dashed=False, both=False):
    ax.annotate(
        "",
        xy=end,
        xytext=start,
        zorder=1,
        arrowprops={
            "arrowstyle": "<|-|>" if both else "-|>",
            "color": GREY if dashed else INK,
            "linewidth": 0.9,
            "linestyle": (0, (4, 3)) if dashed else "-",
            "shrinkA": 0,
            "shrinkB": 0,
            "mutation_scale": 9,
        },
    )


def label(ax, x, y, text, ha="center", color=INK, size=8.5):
    ax.text(
        x,
        y,
        text,
        ha=ha,
        va="center",
        fontsize=size,
        color=color,
        zorder=4,
        linespacing=1.2,
        bbox={"boxstyle": "square,pad=0.12", "facecolor": "white", "edgecolor": "none"},
    )


def save(fig, name):
    fig.savefig(OUT / f"{name}.pdf", metadata={"CreationDate": None})
    plt.close(fig)


def architecture():
    fig, ax = canvas(4.5)
    box(ax, 2.75, 4.2, 1.8, 0.45, "Web browser\n(React client)", fill="white")
    box(ax, 0.8, 2.95, 1.45, 0.55, "CloudFront and S3\nstatic web files")
    box(ax, 2.75, 2.95, 1.8, 0.55, "API Gateway\nREST API, authorizer")
    box(ax, 4.98, 2.95, 1.4, 0.55, "Cognito\nuser pool")
    box(ax, 2.75, 1.75, 1.8, 0.55, "Lambda\nfive functions")
    box(ax, 2.75, 0.45, 1.8, 0.55, "DynamoDB\ntable and index")
    box(ax, 4.98, 1.15, 1.4, 0.55, "CloudWatch\nlogs, alarms")
    arrow(ax, (1.9, 4.2), (0.8, 3.23))
    label(ax, 1.12, 3.82, "1 files")
    arrow(ax, (3.65, 4.2), (5.05, 3.23), both=True)
    label(ax, 4.55, 3.86, "2 sign-in\n3 token")
    arrow(ax, (2.75, 3.97), (2.75, 3.23))
    label(ax, 2.75, 3.6, "4 request and token")
    arrow(ax, (2.75, 2.67), (2.75, 2.03))
    label(ax, 2.75, 2.35, "5 verified claims")
    arrow(ax, (2.75, 1.47), (2.75, 0.73))
    label(ax, 2.75, 1.1, "6 read or write")
    arrow(ax, (3.65, 2.95), (4.28, 2.95), dashed=True)
    label(ax, 3.96, 3.14, "keys", color=GREY)
    arrow(ax, (3.65, 2.75), (4.3, 1.4), dashed=True)
    arrow(ax, (3.65, 1.65), (4.28, 1.3), dashed=True)
    label(ax, 4.3, 2.02, "logs,\nmetrics", color=GREY)
    save(fig, "fig-architecture")


def delivery():
    fig, ax = canvas(2.3)
    box(ax, 0.62, 1.75, 1.1, 0.6, "Git repository\ncode, templates")
    box(ax, 0.62, 0.55, 1.1, 0.6, "GitHub Actions\nchecks")
    box(ax, 2.12, 1.75, 1.15, 0.6, "Developer PC\nsam build,\nchange set")
    box(ax, 3.62, 1.75, 1.15, 0.6, "Cloud-\nFormation")
    box(ax, 5.18, 1.75, 1.3, 0.6, "Backend stack\nWeb client stack")
    box(ax, 5.18, 0.55, 1.3, 0.6, "CloudWatch\nlogs, metrics,\n4 alarms")
    box(ax, 3.62, 0.55, 1.15, 0.6, "SNS e-mail\n(optional)")
    arrow(ax, (0.62, 1.45), (0.62, 0.85))
    label(ax, 0.62, 1.15, "pull request")
    arrow(ax, (1.17, 1.75), (1.55, 1.75))
    arrow(ax, (2.69, 1.75), (3.05, 1.75))
    arrow(ax, (4.19, 1.75), (4.53, 1.75))
    arrow(ax, (5.18, 1.45), (5.18, 0.85))
    arrow(ax, (4.53, 0.55), (4.19, 0.55))
    save(fig, "fig-delivery")


def sequence(name, height, heads, messages, frames=()):
    """Messages are (y, from, to, text, dashed); from == to draws a note on that lifeline."""
    fig, ax = canvas(height)
    xs = [x for x, _ in heads]
    for x, text in heads:
        ax.plot([x, x], [0.08, height - 0.45], color=GREY, linewidth=0.7, zorder=0)
        box(ax, x, height - 0.25, 1.05, 0.38, text, size=8.5)
    for y_top, y_bottom, title in frames:
        ax.add_patch(
            Rectangle(
                (0.08, y_bottom),
                WIDTH - 0.16,
                y_top - y_bottom,
                fill=False,
                edgecolor=GREY,
                linewidth=0.8,
                linestyle=(0, (4, 3)),
            )
        )
        label(ax, 0.14, y_top - 0.1, title, ha="left", color=GREY)
    for y, a, b, text, dashed in messages:
        if a == b:
            label(ax, xs[a], y, text)
            continue
        arrow(ax, (xs[a], y), (xs[b], y), dashed=dashed)
        label(ax, (xs[a] + xs[b]) / 2, y + 0.04 + 0.075 * (text.count("\n") + 1), text)
    save(fig, name)


def request_flow():
    sequence(
        "fig-request-flow",
        3.25,
        [
            (0.6, "API\nGateway"),
            (1.78, "HTTP\nwrapper"),
            (2.95, "Operation,\nservice"),
            (4.12, "Repository"),
            (5.3, "DynamoDB"),
        ],
        [
            (2.5, 0, 1, "PUT, claims", False),
            (2.18, 1, 2, "id, body", False),
            (1.86, 2, 3, "owner = sub", False),
            (1.54, 3, 4, "UpdateItem\nif owner", False),
            (1.1, 4, 3, "new or old item", True),
            (0.78, 3, 2, "note or reason", True),
            (0.46, 2, 1, "note or error", True),
            (0.14, 1, 0, "200, 404,\n403, 409", True),
        ],
    )


def auth_flow():
    sequence(
        "fig-auth-flow",
        4.45,
        [(0.75, "Browser"), (2.3, "Cognito"), (3.95, "API\nGateway"), (5.25, "Lambda")],
        [
            (3.64, 0, 1, "1 /authorize,\ncode_challenge", False),
            (3.28, 1, 0, "2 sign-in page", True),
            (2.95, 0, 1, "3 e-mail, password", False),
            (2.62, 1, 0, "4 code, state", True),
            (2.17, 0, 1, "5 /oauth2/token,\ncode_verifier", False),
            (1.83, 1, 0, "6 tokens", True),
            (1.5, 0, 2, "7 GET /notes, access token", False),
            (1.22, 2, 2, "checks signature,\nissuer, expiry, scope", False),
            (0.72, 2, 0, "invalid: 401 or 403", True),
            (0.45, 2, 3, "8 claims", False),
            (0.16, 3, 0, "9 200 with the notes", True),
        ],
    )


def load():
    data = json.loads((ROOT / "evidence/followup-2026-12/h-load.json").read_text())[
        "levels"
    ]
    x = [d["clients"] for d in data]
    fig, (left, right) = plt.subplots(1, 2, figsize=(WIDTH, 2.7), layout="constrained")
    for key, text, style in (
        ("p99", "99th percentile", "^:"),
        ("p95", "95th percentile", "s--"),
        ("median", "median", "o-"),
    ):
        left.plot(
            x,
            [d["latencyMs"][key] for d in data],
            style,
            color=INK,
            label=text,
            markersize=4,
            linewidth=1,
        )
    left.set_ylim(0, 180)
    left.set_ylabel("Latency (ms)")
    left.legend(frameon=False, loc="lower center")
    right.plot(
        x,
        [d["successfulRps"] for d in data],
        "o-",
        color=INK,
        markersize=4,
        linewidth=1,
    )
    right.set_ylabel("Successful requests per second")
    right.set_ylim(0, 350)
    for ax in (left, right):
        ax.set_xscale("log", base=2)
        ax.set_xticks(x, [str(v) for v in x])
        ax.set_xlabel("Concurrent clients")
        ax.grid(color="#dddddd", linewidth=0.6)
    save(fig, "fig-load")


def compare():
    """Campaign C: the serverless backend and the server variant under the same load."""
    runs = json.loads(
        (ROOT / "evidence/campaign-c-2026-12-27/load-comparison.json").read_text()
    )["runs"]
    fig, (left, right) = plt.subplots(1, 2, figsize=(WIDTH, 2.9), layout="constrained")
    for target, name, color, marker in (
        ("serverless", "serverless", INK, "o"),
        ("server", "server", GREY, "s"),
    ):
        data = [d for d in runs if d["target"] == target and d["run"] in LEVEL_RUNS]
        x = [d["clients"] for d in data]
        for key, text, line in (("median", "median", "-"), ("p95", "p95", "--")):
            left.plot(
                x,
                [d["latencyMs"][key] for d in data],
                line,
                marker=marker,
                color=color,
                label=f"{name}, {text}",
                markersize=4,
                linewidth=1,
            )
        right.plot(
            x,
            [d["successfulRps"] for d in data],
            "-",
            marker=marker,
            color=color,
            label=name,
            markersize=4,
            linewidth=1,
        )
    left.set_ylabel("Latency (ms)")
    left.set_ylim(0, 160)
    right.set_ylabel("Successful requests per second")
    right.set_ylim(0, 1150)
    for ax in (left, right):
        ax.set_xscale("log", base=2)
        ax.set_xticks([1, 2, 4, 8, 16, 32], ["1", "2", "4", "8", "16", "32"])
        ax.set_xlabel("Concurrent clients")
        ax.grid(color="#dddddd", linewidth=0.6)
        ax.legend(frameon=False, loc="upper left")
    save(fig, "fig-compare")


def cost():
    fixed, per_million = 1.10, 4.87
    database = 0.57  # DynamoDB per million requests, paid by the server variant too
    servers = (
        ("t3.small", 0.0216 * 730 + 5.45, "-."),
        ("t4g.small", 0.0172 * 730 + 5.45, "--"),
    )
    fig, ax = plt.subplots(figsize=(WIDTH, 3.0), layout="constrained")
    xs = [0, 6]
    ax.plot(
        xs,
        [fixed + per_million * v for v in xs],
        "-",
        color=INK,
        linewidth=1.4,
        label="serverless estimate",
    )
    for name, price, style in servers:
        ax.plot(
            xs,
            [price + database * v for v in xs],
            style,
            color=GREY,
            linewidth=1.1,
            label=f"server, {name}, with database",
        )
        even = (price - fixed) / (per_million - database)
        total = price + database * even
        ax.plot([even], [total], "o", color=INK, markersize=4)
        ax.plot([even, even], [0, total], ":", color=GREY, linewidth=0.8)
        # The label of the lower break-even stands left of its line, the other right.
        side, shift = ("right", -0.08) if name == "t4g.small" else ("left", 0.08)
        ax.text(even + shift, 1.2, f"{even:.1f} million", ha=side, fontsize=8.5)
    for requests, total in ((0.01, 1.15), (0.3, 2.57), (5.0, 25.70)):
        ax.plot(
            [requests],
            [total],
            "s",
            color="white",
            markeredgecolor=INK,
            markersize=5,
            zorder=5,
        )
    ax.annotate(
        "demonstration and small",
        (0.3, 2.57),
        textcoords="offset points",
        xytext=(9, -5),
        fontsize=8.5,
    )
    ax.annotate(
        "moderate",
        (5.0, 25.70),
        textcoords="offset points",
        xytext=(-6, 6),
        ha="right",
        fontsize=8.5,
    )
    ax.set_xlim(0, 6)
    ax.set_ylim(0, 32)
    ax.set_xlabel("Requests per month (millions)")
    ax.set_ylabel("Cost per month (USD)")
    ax.grid(color="#dddddd", linewidth=0.6)
    ax.legend(frameon=False, loc="upper left")
    save(fig, "fig-cost")


if __name__ == "__main__":
    for draw in (architecture, delivery, request_flow, auth_flow, load, compare, cost):
        draw()
