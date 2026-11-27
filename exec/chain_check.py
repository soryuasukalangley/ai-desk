#!/usr/bin/env python3
"""8:30 AM ET backstop: did the morning chain produce a brief and a tickets file today?

Exit 0 when the chain is complete or the market is closed. Exit 1 with a report on
stdout when something is missing; the workflow turns that into a CHAIN BROKEN issue.
"""
from __future__ import annotations

import sys
from pathlib import Path

from risk import ROOT, now_et

REQUIRED = ["desk/inbox/{d}-brief.md", "desk/tickets/{d}.json"]
CHAIN = ["desk/inbox/{d}-scout.md", "desk/inbox/{d}-analyst.md", "desk/inbox/{d}-skeptic.md"]


def check(root: Path, d: str) -> tuple[bool, str]:
    missing_required = [p.format(d=d) for p in REQUIRED if not (root / p.format(d=d)).exists()]
    missing_chain = [p.format(d=d) for p in CHAIN if not (root / p.format(d=d)).exists()]
    if not missing_required:
        return True, "chain complete"
    lines = [f"CHAIN BROKEN {d}", "", "Missing:"] + [f"- `{p}`" for p in missing_required + missing_chain]
    lines += ["", "Open the morning run in Claude (claude.ai/code/routines → Desk: morning → History) to see where it stopped."]
    return False, "\n".join(lines)


def main() -> int:
    from broker import AlpacaBroker

    today = now_et().date()
    if today not in AlpacaBroker().trading_days(today, today):
        print("market closed today")
        return 0
    ok, report = check(ROOT, today.isoformat())
    print(report)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
