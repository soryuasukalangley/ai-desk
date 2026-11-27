#!/usr/bin/env python3
"""Emergency stop.

  kill:     create desk/KILL, cancel every open BUY (entries), keep protective stops,
            list positions. Nothing new can open while desk/KILL exists.
  flatten:  everything in kill, plus cancel all orders and close every position at market.

Unlike the article's kill.py, plain kill keeps your stops: cancelling them would leave
open positions unprotected exactly when something has gone wrong.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from ledger import append_event
from risk import KILL_PATH, LEDGER_PATH, now_et


def kill(broker, *, flatten: bool, now: datetime, by: str, kill_path: Path = KILL_PATH, ledger: Path = LEDGER_PATH) -> dict:
    kill_path.parent.mkdir(parents=True, exist_ok=True)
    kill_path.write_text(f"KILL set {now.isoformat(timespec='seconds')} by {by}{' (flatten)' if flatten else ''}\n")
    cancelled, errors, closed = [], [], []
    for o in broker.open_orders():
        if o.status == "held":
            continue  # OTO legs go away with their parent
        if flatten or o.side == "buy":
            try:
                broker.cancel(o.id, wait=flatten)
                cancelled.append(f"{o.side} {o.symbol} {o.type} ({o.id})")
            except Exception as exc:
                errors.append(f"cancel {o.id}: {str(exc)[:200]}")
    if flatten:
        for p in broker.positions():
            try:
                order = broker.close_position(p.symbol)
                closed.append(f"{p.symbol} {p.qty:g} ({order.id})")
            except Exception as exc:
                errors.append(f"close {p.symbol}: {str(exc)[:200]}")
    positions = [f"{p.symbol} {p.qty:g} @ {p.avg_entry_price:.2f}" for p in broker.positions()]
    summary = {"flatten": flatten, "cancelled": cancelled, "closed": closed, "positions_left": positions, "errors": errors}
    append_event({"event": "FLATTEN" if flatten else "KILL", "by": by, **summary}, ledger)
    return summary


def main() -> int:
    from broker import AlpacaBroker

    ap = argparse.ArgumentParser()
    ap.add_argument("--flatten", action="store_true")
    ap.add_argument("--by", default="manual")
    args = ap.parse_args()
    print(json.dumps(kill(AlpacaBroker(), flatten=args.flatten, now=now_et(), by=args.by), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
