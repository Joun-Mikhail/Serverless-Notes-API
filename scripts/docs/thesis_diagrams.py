"""Diagrams of the thesis: TikZ with the thesis font, compiled to vector PDF.

Colours have one meaning in every figure (see thesis_figures.py): blue is the serverless
backend, orange the server variant, green the database, dark red an error. Line styles and
labels carry the same information, so the figures also work in black and white.

The AWS service icons are the official AWS Architecture Icons, which AWS allows to be used in
architecture diagrams. They are not part of this repository: download the icon package from
https://aws.amazon.com/architecture/icons/ and pass its unpacked folder.

    python scripts/docs/thesis_diagrams.py --icons /path/to/unpacked/icon-package
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/thesis/figures/print"

ICONS = {
    "apigw": "Arch_Amazon-API-Gateway_48",
    "lambda": "Arch_AWS-Lambda_48",
    "dynamodb": "Arch_Amazon-DynamoDB_48",
    "cognito": "Arch_Amazon-Cognito_48",
    "cloudfront": "Arch_Amazon-CloudFront_48",
    "s3": "Arch_Amazon-Simple-Storage-Service_48",
    "cloudwatch": "Arch_Amazon-CloudWatch_48",
    "sns": "Arch_Amazon-Simple-Notification-Service_48",
    "cfn": "Arch_AWS-CloudFormation_48",
    "ec2": "Arch_Amazon-EC2_48",
    "user": "Res_User_48_Light",
}

PREAMBLE = r"""\documentclass[border=1pt]{standalone}
\usepackage[T1]{fontenc}
\usepackage{lmodern,amssymb,graphicx}
\usepackage{tikz}
\usetikzlibrary{arrows.meta,positioning,shapes.geometric,fit,backgrounds,calc}
\definecolor{sless}{HTML}{2A78D6}
\definecolor{server}{HTML}{D9641E}
\definecolor{data}{HTML}{12916A}
\definecolor{err}{HTML}{A3195B}
\definecolor{ink}{HTML}{111111}
\definecolor{muted}{HTML}{5C6066}
\definecolor{rule}{HTML}{B9BEC6}
\newcommand\fs{\fontsize{9}{10.8}\selectfont}
\newcommand\fsm{\fontsize{8.5}{10}\selectfont}
\tikzset{
  every node/.style={font=\fs, text=ink},
  box/.style={draw=muted, rounded corners=2pt, align=center, inner sep=4pt, line width=0.7pt},
  sbox/.style={box, draw=sless, fill=sless!8},
  vbox/.style={box, draw=server, fill=server!10, dashed},
  dbox/.style={box, draw=data, fill=data!9},
  ebox/.style={box, draw=err, fill=err!8},
  grp/.style={draw=rule, rounded corners=3pt, line width=0.7pt, inner sep=5pt},
  gname/.style={font=\fsm, text=muted},
  flow/.style={-{Stealth[length=5pt]}, line width=0.8pt, draw=ink},
  side/.style={flow, dashed, draw=muted},
  lab/.style={font=\fsm, fill=white, inner sep=1.5pt, align=center},
}
% #1 name, #2 position, #3 icon file, #4 caption below the icon
\newcommand\icon[4]{%
  \node[inner sep=1pt] (#1) at #2 {\includegraphics[width=8.5mm]{#3}};
  \node[font=\fsm, align=center, anchor=north, inner sep=1pt] (#1-t) at (#1.south) {#4};}
"""


def compile_tex(name: str, body: str, icons: dict[str, str], work: Path) -> None:
    for key, path in icons.items():
        body = body.replace(f"<{key}>", path)
    tex = PREAMBLE + "\\begin{document}\n\\begin{tikzpicture}\n" + body + "\\end{tikzpicture}\n\\end{document}\n"
    (work / f"{name}.tex").write_text(tex, encoding="utf-8")
    run = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", f"{name}.tex"],
        cwd=work,
        check=False,
        capture_output=True,
        text=True,
    )
    if run.returncode:
        raise SystemExit(f"{name}: LaTeX failed\n{run.stdout[-2500:]}")
    shutil.copy(work / f"{name}.pdf", OUT / f"{name}.pdf")
    print(name)


def architecture() -> str:
    return r"""
\icon{user}{(0,0)}{<user>}{Web browser\\React client}
\icon{cf}{(2.95,2.3)}{<cloudfront>}{CloudFront}
\icon{s3}{(5.15,2.3)}{<s3>}{S3 bucket}
\icon{cog}{(2.95,-2.6)}{<cognito>}{Cognito\\user pool}
\icon{api}{(4.7,0)}{<apigw>}{API Gateway\\REST API,\\authorizer}
\icon{fn}{(8.45,0)}{<lambda>}{Lambda\\seven functions}
\icon{db}{(12.15,0)}{<dynamodb>}{DynamoDB table\\and index}
\icon{cw}{(8.45,-3.05)}{<cloudwatch>}{CloudWatch\\logs, alarms}
\begin{scope}[on background layer]
  \node[grp, fit=(user)(user-t), inner xsep=4pt] (g1) {};
  \node[grp, fit=(cf)(cf-t)(s3)(s3-t), inner xsep=9pt] (g2) {};
  \node[grp, fit=(cog)(cog-t), inner xsep=9pt] (g3) {};
  \node[grp, fit=(api)(api-t), inner xsep=5pt] (g4) {};
  \node[grp, draw=sless, fill=sless!5, fit=(fn)(fn-t), inner xsep=5pt] (g5) {};
  \node[grp, draw=data, fill=data!6, fit=(db)(db-t), inner xsep=5pt] (g6) {};
  \node[grp, fit=(cw)(cw-t), inner xsep=9pt] (g7) {};
\end{scope}
\node[gname, anchor=north] at (g1.south) {Client};
\node[gname, anchor=north] at (g2.south) {Web delivery};
\node[gname, anchor=north] at (g3.south) {Identity};
\node[gname, anchor=north] at (g4.south) {API};
\node[gname, anchor=north] at (g5.south) {Compute};
\node[gname, anchor=north] at (g6.south) {Data};
\node[gname, anchor=north] at (g7.south) {Monitoring};
\draw[flow] (user.north) |- node[lab, pos=0.75] {1 files} (cf.west);
\draw[flow] (cf) -- (s3);
\draw[flow, {Stealth[length=5pt]}-{Stealth[length=5pt]}] (g1.west) -- ++(-0.22,0) |- node[lab, pos=0.75] {2 sign-in\\3 tokens} (cog.west);
\draw[flow] (user.east) -- node[lab] {4 request\\and token} (api.west);
\draw[side] (api-t.west) -| node[lab, pos=0.75] {keys} (cog.north);
\draw[flow] (api) -- node[lab] {5 claims} (fn);
\draw[flow] (fn) -- node[lab, pos=0.46] {6 read,\\write} (db);
\draw[side] ([yshift=-4mm]g5.east) -- ++(0.55,0) |- node[lab, pos=0.25] {logs} (g7.east);
\draw[side] (g4.east |- 0,-1.72) -| node[lab, pos=0.25] {logs, metrics} ([xshift=-6mm]g7.north);
"""


def delivery() -> str:
    return r"""
\node[box, minimum width=26mm, minimum height=12mm] (git) at (0,0) {Git repository\\code, templates};
\node[box, minimum width=26mm, minimum height=12mm] (ci) at (0,-2.6) {GitHub Actions\\checks};
\node[box, minimum width=27mm, minimum height=12mm] (pc) at (3.8,0) {Developer's PC\\build, change set};
\icon{cfn}{(7.1,0)}{<cfn>}{CloudFormation}
\node[sbox, minimum width=31mm, minimum height=12mm] (st) at (10.9,0) {Backend stack\\Web client stack};
\icon{cw}{(10.9,-2.4)}{<cloudwatch>}{CloudWatch\\logs, 5 alarms}
\icon{sns}{(7.1,-2.4)}{<sns>}{SNS e-mail}
\draw[flow] (git) -- node[lab] {pull request} (ci);
\draw[flow] (git) -- (pc);
\draw[flow] (pc) -- (cfn);
\draw[flow] (cfn) -- (st);
\draw[side] (st) -- node[lab] {logs, metrics} (cw.north);
\draw[side] (cw) -- node[lab] {alarm} (sns);
"""


def sequence(heads, messages, width_cm=14.4, frames=()) -> str:
    """heads: (x, text); messages: (y, from, to, text, style); from == to is a note."""
    bottom = min(m[0] for m in messages) - 0.45
    out = []
    for i, (x, text) in enumerate(heads):
        out.append(rf"\node[box, fill=rule!25, minimum width=22mm, minimum height=9mm] (h{i}) at ({x},0) {{{text}}};")
        out.append(rf"\draw[rule, line width=0.7pt] (h{i}.south) -- ({x},{bottom:.2f});")
    for y_top, y_bottom, title, x0, x1 in frames:
        out.append(rf"\draw[muted, dashed, rounded corners=2pt] ({x0},{y_bottom}) rectangle ({x1},{y_top});")
        out.append(rf"\node[lab, anchor=west, text=muted] at ({x0 + 0.1},{y_top}) {{{title}}};")
    for y, a, b, text, style in messages:
        xa, xb = heads[a][0], heads[b][0]
        if a == b:
            out.append(rf"\node[box, fill=white, font=\fsm, inner sep=3pt] at ({xa},{y}) {{{text}}};")
            continue
        kind = {"call": "flow", "reply": "side", "error": "flow, dashed, draw=err", "ok": "side, draw=ink"}[style]
        colour = ", text=err" if style == "error" else ""
        out.append(rf"\draw[{kind}] ({xa},{y}) -- node[lab, above=1.8pt{colour}] {{{text}}} ({xb},{y});")
    return "\n".join(out) + "\n"


def auth_flow() -> str:
    return sequence(
        [(1.0, "Browser"), (6.3, r"Cognito\\user pool"), (10.5, r"API\\Gateway"), (13.7, r"Lambda\\function")],
        [
            (-1.12, 0, 1, r"1 /oauth2/authorize, code\_challenge", "call"),
            (-1.75, 1, 0, "2 hosted sign-in page", "reply"),
            (-2.38, 0, 1, "3 e-mail and password", "call"),
            (-3.02, 1, 0, "4 redirect with code and state", "reply"),
            (-3.65, 0, 1, r"5 /oauth2/token, code\_verifier", "call"),
            (-4.28, 1, 0, "6 ID, access, refresh token", "reply"),
            (-5.04, 0, 2, "7 GET /notes with the access token", "call"),
            (-5.71, 2, 2, r"signature, issuer,\\expiry, route scope", "call"),
            (-6.62, 2, 0, "token or scope invalid: 401 or 403", "error"),
            (-7.25, 2, 3, "8 verified claims", "call"),
            (-7.88, 3, 0, "9 200 with the notes", "ok"),
        ],
    )


def request_flow() -> str:
    return sequence(
        [(1.0, r"API\\Gateway"), (4.2, r"HTTP\\wrapper"), (7.3, r"Operation,\\service"), (10.4, "Repository"), (13.3, "DynamoDB")],
        [
            (-1.15, 0, 1, "PUT, claims", "call"),
            (-1.85, 1, 2, "id, body", "call"),
            (-2.55, 2, 3, "owner = sub", "call"),
            (-3.4, 3, 4, r"UpdateItem\\if owner", "call"),
            (-4.3, 4, 3, "new or old item", "reply"),
            (-5.0, 3, 2, "note or reason", "reply"),
            (-5.7, 2, 1, "note or error", "reply"),
            (-6.55, 1, 0, r"200, or 404,\\403, 409", "reply"),
        ],
    )


def two_editors() -> str:
    return sequence(
        [(1.0, r"Editor A\\(laptop)"), (4.6, r"Editor B\\(phone)"), (9.2, r"API and\\function"), (13.2, "DynamoDB")],
        [
            (-1.15, 0, 2, "1 GET the note", "call"),
            (-1.75, 2, 0, "version 1", "reply"),
            (-2.45, 1, 2, "2 GET the note", "call"),
            (-3.05, 2, 1, "version 1", "reply"),
            (-3.9, 0, 2, "3 PUT, version 1", "call"),
            (-4.6, 2, 3, "UpdateItem if version = 1", "call"),
            (-5.3, 3, 2, "stored: version 2", "reply"),
            (-6.0, 2, 0, "200, version 2", "ok"),
            (-6.85, 1, 2, "4 PUT, version 1", "call"),
            (-7.55, 2, 3, "UpdateItem if version = 1", "call"),
            (-8.25, 3, 2, "condition failed, old item", "error"),
            (-8.95, 2, 1, r"409 VERSION\_CONFLICT", "error"),
            (-9.65, 1, 1, r"nothing overwritten;\\load version 2", "call"),
        ],
    )


def data_model() -> str:
    return r"""
\node[dbox, align=left, inner sep=6pt, text width=43mm] (t) at (6.75,0) {%
  \textbf{Table of the notes}\\[2pt]
  \textbf{PK}\quad\texttt{noteId}\\[1pt]
  \textcolor{muted}{\rule{40mm}{0.4pt}}\\
  \texttt{userId}, \texttt{userSortKey}\\
  \texttt{title}, \texttt{content}, \texttt{version}\\
  \texttt{createdAt}, \texttt{updatedAt}};
\node[dbox, align=left, inner sep=6pt, text width=43mm] (g) at (6.75,-3.9) {%
  \textbf{Global secondary index \texttt{byUser}}\\[2pt]
  \textbf{PK}\quad\texttt{userId}\\
  \textbf{SK}\quad\texttt{userSortKey} =\\
  \quad\texttt{createdAt\#noteId}\\[1pt]
  \textcolor{muted}{\rule{40mm}{0.4pt}}\\
  all other attributes (copy)};
\draw[side, draw=data] (t) -- node[lab] {copied asynchronously} (g);
\node[box, text width=35mm] (c) at (0,1.35) {\textbf{Create}: \texttt{PutItem}\\if \texttt{noteId} is new};
\node[box, text width=35mm] (r) at (0,0) {\textbf{Read one}: \texttt{GetItem}\\strongly consistent};
\node[box, text width=35mm] (u) at (0,-1.35) {\textbf{Update, delete}\\if the owner is the caller};
\node[box, text width=35mm] (l) at (0,-3.9) {\textbf{List own}: \texttt{Query}\\newest first, in pages};
\draw[flow] (c.east) -- (t.west |- c);
\draw[flow] (r.east) -- (t.west |- r);
\draw[flow] (u.east) -- (t.west |- u);
\draw[flow] (l.east) -- (g.west |- l);
\node[box, draw=rule, text width=24mm] (co) at (11.35,-1.95) {\textbf{Cognito user}\\\texttt{sub}, e-mail};
\draw[side] (co.north) |- node[lab, pos=0.22] {\texttt{userId}\\= \texttt{sub}} (t.east);
"""


def decision() -> str:
    steps = [
        (r"token usable,\\scope granted?", r"no", r"\textbf{401} or \textbf{403}\\by API Gateway"),
        (r"identifier and\\body valid?", r"no", r"\textbf{400} (body\\also 413, 415)"),
        (r"note exists?", r"no", r"\textbf{404}\\NOT\_FOUND"),
        (r"owner =\\caller?", r"no", r"\textbf{403}\\FORBIDDEN"),
        (r"PUT with an\\old version?", r"yes", r"\textbf{409}\\VERSION\_CONFLICT"),
    ]
    out = [r"\node[box, fill=rule!25] (start) at (0,1.55) {request to\\/notes/\{id\}};"]
    out.append(r"\draw[flow] (start) -- (0,0.5);")
    for i, (question, branch, result) in enumerate(steps):
        x = (0, 2.85, 5.7, 8.55, 11.78)[i]
        out.append(rf"\node[box, draw=muted, rounded corners=9pt, inner sep=1pt, font=\fsm, minimum width=21mm, minimum height=10mm] (q{i}) at ({x},0) {{{question}}};")
        out.append(rf"\node[ebox, font=\fsm, inner sep=2pt, minimum width=26mm, minimum height=11mm] (e{i}) at ({x},-1.9) {{{result}}};")
        out.append(rf"\draw[flow, draw=err] (q{i}) -- node[lab, right=1.5pt, pos=0.4] {{{branch}}} (e{i});")
        if i:
            passed = "no" if steps[i - 1][1] == "yes" else "yes"
            out.append(rf"\draw[flow] (q{i - 1}) -- node[lab, above=1.5pt, pos=0.4] {{{passed}}} (q{i});")
    out.append(r"\node[sbox, minimum width=21mm] (ok) at (11.78,1.55) {\textbf{200}};")
    out.append(r"\draw[flow] (q4) -- node[lab, right=1.5pt, pos=0.4] {no} (ok);")
    return "\n".join(out) + "\n"


def setup_c() -> str:
    return r"""
\icon{gen}{(0,0)}{<ec2>}{Load generator\\\texttt{c7i-flex.large}}
\icon{api}{(4.6,1.7)}{<apigw>}{API Gateway}
\icon{fn}{(8.3,1.7)}{<lambda>}{Lambda, 256 MB\\five functions}
\icon{db}{(12.15,1.7)}{<dynamodb>}{DynamoDB table\\of the stack}
\node[vbox, minimum width=52mm, minimum height=17mm] (srv) at (6.45,-2.1) {};
\node[inner sep=0pt] at ([xshift=7mm]srv.west) {\includegraphics[width=8.5mm]{<ec2>}};
\node[font=\fsm, anchor=west, align=left] at ([xshift=13mm]srv.west) {\texttt{t4g.small}: gunicorn,\\4 $\times$ 8 threads, TLS,\\token check with PyJWT};
\icon{db2}{(12.15,-2.0)}{<dynamodb>}{temporary table,\\same schema}
\draw[flow, draw=sless, line width=1.4pt] (gen.east) |- node[lab, pos=0.7] {HTTPS} (api.west);
\draw[flow, draw=sless, line width=1.4pt] (api) -- (fn);
\draw[flow, draw=sless, line width=1.4pt] (fn) -- (db);
\draw[flow, draw=server, line width=1.4pt, dashed] (gen-t.south) |- node[lab, pos=0.75] {HTTPS} (srv.west);
\draw[flow, draw=server, line width=1.4pt, dashed] (srv.east) -- (db2);
\node[lab, text=sless] at (6.45,2.65) {serverless path (solid)};
\node[lab, text=server] at (6.45,-3.35) {server path (dashed)};
\begin{scope}[on background layer]
  \node[grp, fit=(gen)(gen-t)(api)(db)(db-t)(db2)(db2-t)(srv), inner xsep=5pt, inner ysep=19pt] (r) {};
\end{scope}
\node[gname, anchor=south west] at (r.south west) {region \texttt{eu-north-1}};
"""


def timeline() -> str:
    # seconds after 01:50:00 UTC on 27 December 2026, from incident-faulty-deployment.json
    def x(minute: int, second: int = 0) -> float:
        return ((minute - 50) * 60 + second) / 600 * 12.6

    out = [rf"\draw[flow] (-0.2,0) -- ({x(60) + 0.75:.2f},0) node[right, font=\fsm] {{UTC}};"]
    for minute in range(50, 61, 2):
        label = f"01:{minute:02d}" if minute < 60 else "02:00"
        out.append(rf"\draw ({x(minute):.2f},0.08) -- ({x(minute):.2f},-0.08) node[below, font=\fsm] {{{label}}};")
    out.append(rf"\fill[err!18] ({x(51, 20):.2f},0.08) rectangle ({x(55, 3):.2f},0.42);")
    out.append(rf"\node[font=\fsm, text=err] at ({(x(51, 20) + x(53, 0)) / 2 + 0.2:.2f},0.25) {{faulty package}};")
    # (time of the event, horizontal centre of its label, style, text)
    events = [
        (x(51, 20), 1.0, "ebox", r"01:51:20\\faulty deployment\\complete"),
        (x(53, 30), 3.8, "ebox", r"in minute 01:53\\115 server errors"),
        (x(54, 4), 6.65, "ebox", r"01:54:04 and :14\\two alarms,\\e-mails at 01:54"),
        (x(55, 3), 9.5, "sbox", r"01:55:03\\correct package\\complete"),
        (x(59, 4), 12.3, "sbox", r"01:59\\both alarms\\back to OK"),
    ]
    for position, centre, style, text in events:
        out.append(rf"\node[{style}, font=\fsm, inner sep=2.5pt, minimum width=26mm, minimum height=13mm, anchor=south] (n) at ({centre},1.15) {{{text}}};")
        out.append(rf"\draw[muted] ({position:.2f},0) -- ({position:.2f},0.55) -- (n.south);")
        out.append(rf"\fill[ink] ({position:.2f},0) circle (1.6pt);")
    return "\n".join(out) + "\n"


def lifecycle() -> str:
    # Phases of one Lambda execution environment, left to right; widths are not to scale.
    out = []
    phases = [
        (0.0, 3.0, "ebox", r"\textbf{Init}\\start the runtime,\\load the code"),
        (3.0, 5.0, "sbox", r"\textbf{Invoke}\\request 1"),
        (5.0, 7.7, "box, dashed, fill=rule!15", r"idle\\(frozen)"),
        (7.7, 9.7, "sbox", r"\textbf{Invoke}\\request 2"),
        (9.7, 12.4, "box, dashed, fill=rule!15", r"idle\\(frozen)"),
        (12.4, 14.6, "box", r"\textbf{Shutdown}\\by AWS"),
    ]
    for x0, x1, style, text in phases:
        width = (x1 - x0) * 10 - 2.6
        out.append(rf"\node[{style}, font=\fsm, minimum width={width:.1f}mm, minimum height=15mm, "
                   rf"inner sep=2pt, anchor=west] at ({x0},0) {{{text}}};")
    brace = r"\draw[line width=0.7pt, draw=%s] (%s,%s) -- (%s,%s) -- (%s,%s) -- (%s,%s);"
    out.append(brace % ("err", 0.05, 0.9, 0.05, 1.05, 4.95, 1.05, 4.95, 0.9))
    out.append(r"\node[font=\fsm, text=err, anchor=south] at (2.5,1.08) {cold start: request 1 waits for Init};")
    out.append(brace % ("sless", 7.75, 0.9, 7.75, 1.05, 9.65, 1.05, 9.65, 0.9))
    out.append(r"\node[font=\fsm, text=sless, anchor=south] at (8.7,1.08) {warm start: no Init};")
    out.append(r"\draw[flow] (0,-1.15) -- (14.6,-1.15) node[midway, lab] {time, one execution environment};")
    return "\n".join(out) + "\n"


DIAGRAMS = {
    "fig-lifecycle": lifecycle,
    "fig-architecture": architecture,
    "fig-delivery": delivery,
    "fig-auth-flow": auth_flow,
    "fig-request-flow": request_flow,
    "fig-data-model": data_model,
    "fig-decision": decision,
    "fig-two-editors": two_editors,
    "fig-setup-c": setup_c,
    "fig-timeline": timeline,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--icons", required=True, type=Path, help="unpacked AWS Architecture Icons package")
    parser.add_argument("only", nargs="*", help="names of the diagrams to draw (default: all)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        icons = {}
        for key, stem in ICONS.items():
            svg = next(p for p in args.icons.rglob(f"{stem}.svg") if "__MACOSX" not in p.parts)
            subprocess.run(["rsvg-convert", "-f", "pdf", "-o", str(work / f"{key}.pdf"), str(svg)], check=True)
            icons[key] = f"{key}.pdf"
        for name, draw in DIAGRAMS.items():
            if not args.only or name in args.only:
                compile_tex(name, draw(), icons, work)


if __name__ == "__main__":
    main()
