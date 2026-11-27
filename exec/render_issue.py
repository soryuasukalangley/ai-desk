#!/usr/bin/env python3
"""Turn a desk file into a GitHub issue body.

  python exec/render_issue.py brief 2026-11-30 > body.md
  python exec/render_issue.py file desk/journal/week-2026-48.md > body.md

The text comes from agents, so @mentions are neutralised and the body is truncated.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from risk import ROOT

MAX = 60_000


def defang(text: str) -> str:
    return re.sub(r"@(?=[A-Za-z0-9-])", "@​", text)


def brief_body(d: str, root: Path = ROOT) -> tuple[str, int]:
    brief_path = root / "desk" / "inbox" / f"{d}-brief.md"
    tickets_path = root / "desk" / "tickets" / f"{d}.json"
    brief = brief_path.read_text() if brief_path.exists() else "_No brief file._"
    tickets = []
    if tickets_path.exists():
        try:
            tickets = json.loads(tickets_path.read_text()).get("tickets", [])
        except json.JSONDecodeError:
            brief += "\n\n**tickets file is not valid JSON**"
    parts = [defang(brief).strip()]
    if tickets:
        rows = ["| # | Ticker | Limit | Stop | Shares* | Risk $* | Thesis |", "|---|---|---|---|---|---|---|"]
        for t in tickets:
            thesis = defang(str(t.get("thesis", ""))).replace("|", "/")[:160]
            rows.append(f"| {t.get('n')} | {t.get('symbol')} | {t.get('limit_price')} | {t.get('stop_price')} | {t.get('shares')} | {t.get('risk_usd')} | {thesis} |")
        parts += ["", "### Tickets", *rows, "", "\\* Shares and risk are recomputed by `exec/risk_check.py` against the live account when you approve."]
        parts += ["", "**Reply** `/approve 1 3` to place tickets 1 and 3 (today, before the cutoff). Also: `/pause`, `/resume`, `/kill`, `/flatten`, `/unkill`, `/status`."]
    else:
        parts += ["", "No tickets today. Commands still work here: `/status`, `/pause`, `/kill`."]
    return "\n".join(parts)[:MAX], len(tickets)


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "brief":
        body, n = brief_body(argv[2])
        print(body)
        print(f"tickets={n}", file=sys.stderr)
        return 0
    if len(argv) == 3 and argv[1] == "file":
        print(defang(Path(argv[2]).read_text())[:MAX])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
