#!/usr/bin/env python3
"""Handle the PM's slash command from a GitHub issue comment.

The workflow only calls this for comments by the repo owner on issues labelled
desk-brief, and passes the comment body and issue title through environment
variables (never interpolated into a shell). Commands:

  /approve 1 3   place tickets 1 and 3 from that issue's date (today only)
  /pause         no new entries until /resume
  /resume
  /kill          create desk/KILL, cancel open entries, keep stops
  /flatten       kill + cancel everything + close all positions at market
  /unkill        remove desk/KILL
  /status        positions, open orders and flags
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime
from pathlib import Path

CMD_RE = re.compile(r"^/(approve|pause|resume|kill|flatten|unkill|status)\b(.*)$", re.IGNORECASE)
TITLE_RE = re.compile(r"Desk brief (\d{4}-\d{2}-\d{2})")
HELP = "Commands: `/approve 1 3`, `/pause`, `/resume`, `/kill`, `/flatten`, `/unkill`, `/status`."


def parse(body: str) -> tuple[str, list[int]] | None:
    first = next((line.strip() for line in body.splitlines() if line.strip()), "")
    m = CMD_RE.match(first)
    if not m:
        return None
    cmd = m.group(1).lower()
    nums = sorted({int(x) for x in re.findall(r"\b\d{1,2}\b", m.group(2))}) if cmd == "approve" else []
    return cmd, nums


def run(cmd: str, nums: list[int], *, title: str, broker, root: Path, now: datetime, actor: str, limits: dict) -> str:
    import json

    from kill import kill
    from place_order import place_tickets, results_markdown
    from risk import halt_flags

    kill_path, pause_path = root / "desk" / "KILL", root / "desk" / "PAUSE"
    ledger = root / "desk" / "journal" / "orders.jsonl"

    if cmd == "approve":
        if not nums:
            return "No ticket numbers found. Example: `/approve 1 3`."
        m = TITLE_RE.search(title)
        if not m:
            return "This issue isn't a dated desk brief, so there's nothing to approve here."
        d = m.group(1)
        if d != now.date().isoformat():
            return f"These tickets are from {d}. Only today's tickets ({now.date().isoformat()}) can be approved."
        path = root / "desk" / "tickets" / f"{d}.json"
        if not path.exists():
            return f"`desk/tickets/{d}.json` doesn't exist."
        doc = json.loads(path.read_text())
        results = place_tickets(doc, nums, broker, limits, now=now, approved_by=actor, ledger=ledger, flags=halt_flags(kill_path, pause_path))
        return f"**/approve {' '.join(map(str, nums))}** by @{actor}\n\n" + results_markdown(results)

    if cmd == "pause":
        pause_path.write_text(f"PAUSE set {now.isoformat(timespec='seconds')} by {actor}\n")
        return "Paused. No new entries until `/resume`. Stops and day-5 exits keep running."
    if cmd == "resume":
        pause_path.unlink(missing_ok=True)
        return "Resumed." + (" Note: desk/KILL still exists; `/unkill` to clear it." if kill_path.exists() else "")
    if cmd in ("kill", "flatten"):
        s = kill(broker, flatten=cmd == "flatten", now=now, by=actor, kill_path=kill_path, ledger=ledger)
        lines = [f"**{cmd.upper()}** set. Nothing new can open until `/unkill`."]
        lines += ["", "Cancelled:"] + [f"- {c}" for c in s["cancelled"] or ["(none)"]]
        if cmd == "flatten":
            lines += ["", "Closed:"] + [f"- {c}" for c in s["closed"] or ["(none)"]]
        lines += ["", "Positions left:"] + [f"- {p}" for p in s["positions_left"] or ["(none)"]]
        if s["errors"]:
            lines += ["", "**Errors:**"] + [f"- {e}" for e in s["errors"]]
        if cmd == "kill" and s["positions_left"]:
            lines += ["", "Stops were kept. `/flatten` closes everything at market."]
        return "\n".join(lines)
    if cmd == "unkill":
        kill_path.unlink(missing_ok=True)
        return "KILL cleared."
    if cmd == "status":
        a = broker.account()
        pos = [f"- {p.symbol} {p.qty:g} @ {p.avg_entry_price:.2f} (now {p.current_price})" for p in broker.positions()] or ["- (none)"]
        ords = [f"- {o.side} {o.symbol} {o.type} {o.qty:g} {o.status} stop={o.stop_price} limit={o.limit_price}" for o in broker.open_orders()] or ["- (none)"]
        flags = halt_flags(kill_path, pause_path) or ["none"]
        return "\n".join([f"Equity ${a.equity:,.2f} (prev close ${a.last_equity:,.2f}). Flags: {', '.join(flags)}", "", "Positions:", *pos, "", "Open orders:", *ords])
    return HELP


def main() -> int:
    from broker import AlpacaBroker
    from risk import ROOT, load_limits, now_et

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    body, title, actor = os.environ.get("COMMENT_BODY", ""), os.environ.get("ISSUE_TITLE", ""), os.environ.get("ACTOR", "unknown")

    parsed = parse(body)
    if parsed is None:
        Path(args.out).write_text("")  # not a command: say nothing
        return 0
    cmd, nums = parsed
    try:
        text = run(cmd, nums, title=title, broker=AlpacaBroker(), root=ROOT, now=now_et(), actor=actor, limits=load_limits())
    except Exception as exc:
        text = f"`/{cmd}` failed: {type(exc).__name__}: {str(exc)[:500]}"
    Path(args.out).write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
