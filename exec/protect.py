#!/usr/bin/env python3
"""Re-arm protective stops. Runs every trading morning before the open and again after it.

Why this exists: an OTO stop leg shares the entry's time-in-force. The entry is a DAY
order, so its stop can expire at the close of day 1, leaving days 2-5 unprotected.
This script finds any position without a working stop and places a GTC stop at the
planned stop price from the ledger. It skips symbols whose entry is still working,
because the OTO leg covers those.
"""
from __future__ import annotations

import json
import math
import sys
from datetime import datetime
from pathlib import Path

from broker import STOP_TYPES
from ledger import append_event, latest_placed, read_events
from risk import LEDGER_PATH, now_et


def protect(broker, *, now: datetime, ledger: Path = LEDGER_PATH) -> list[dict]:
    planned = latest_placed(read_events(ledger))
    orders = broker.open_orders()
    actions = []
    for p in broker.positions():
        qty = math.floor(p.qty)
        if qty <= 0:
            continue
        if any(o.symbol == p.symbol and o.side == "buy" for o in orders):
            actions.append({"symbol": p.symbol, "action": "SKIP", "detail": "entry still working; its OTO stop covers it"})
            continue
        if any(o.symbol == p.symbol and o.side == "sell" and o.type == "market" for o in orders):
            actions.append({"symbol": p.symbol, "action": "SKIP", "detail": "exit order working"})
            continue
        stops = [o for o in orders if o.symbol == p.symbol and o.side == "sell" and o.type in STOP_TYPES and o.status != "held"]
        covered = sum(o.qty - o.filled_qty for o in stops)
        if covered >= qty:
            continue
        rec = planned.get(p.symbol)
        if rec is None:
            actions.append({"symbol": p.symbol, "action": "ALERT", "detail": "position has no stop and no planned stop on record; protect it by hand"})
            continue
        for o in stops:  # partial cover: replace with one stop for the full position
            broker.cancel(o.id)
        stop_price = float(rec["stop_price"])
        cid = f"desk-stop-{p.symbol}-{now:%Y%m%d%H%M}"
        try:
            order = broker.submit_stop(p.symbol, qty, stop_price, cid)
        except Exception as exc:
            actions.append({"symbol": p.symbol, "action": "ALERT", "detail": f"could not place stop: {str(exc)[:300]}"})
            continue
        append_event({"event": "STOP_REARMED", "symbol": p.symbol, "qty": qty, "stop_price": stop_price, "order_id": order.id}, ledger)
        actions.append({"symbol": p.symbol, "action": "STOP REARMED", "detail": f"GTC stop {qty} @ {stop_price:.2f}"})
    return actions


def main() -> int:
    from broker import AlpacaBroker

    actions = protect(AlpacaBroker(), now=now_et())
    print(json.dumps(actions, indent=2))
    return 2 if any(a["action"] == "ALERT" for a in actions) else 0


if __name__ == "__main__":
    sys.exit(main())
