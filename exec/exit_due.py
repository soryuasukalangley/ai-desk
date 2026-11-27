#!/usr/bin/env python3
"""Time exit: close every desk position on (or past) its Nth trading day, N = hold_days.

The entry day counts as day 1. ">=" rather than "==" means a missed run catches up
the next day. Cancels the position's stops first, waits for the cancel, re-reads the
position, then closes exactly what is held (never opens a short). Scheduled twice in
the afternoon so one late or failed run gets a second chance.
"""
from __future__ import annotations

import json
import math
import sys
from datetime import date, datetime
from pathlib import Path

from ledger import append_event, latest_placed, read_events
from risk import LEDGER_PATH, load_limits, now_et


def exit_due(broker, limits: dict, *, now: datetime, ledger: Path = LEDGER_PATH) -> list[dict]:
    today = now.date()
    if not broker.market_is_open():
        return [{"symbol": "", "action": "SKIP", "detail": "market is closed"}]
    planned = latest_placed(read_events(ledger))
    actions = []
    for p in broker.positions():
        if p.qty <= 0:
            continue
        rec = planned.get(p.symbol)
        if rec is None:
            actions.append({"symbol": p.symbol, "action": "SKIP", "detail": "not a desk position"})
            continue
        entry_day = date.fromisoformat(rec["date"])
        day_n = len(broker.trading_days(entry_day, today))
        if day_n < limits["hold_days"]:
            continue
        sells = [o for o in broker.open_orders() if o.symbol == p.symbol and o.side == "sell"]
        if any(o.type == "market" for o in sells):
            actions.append({"symbol": p.symbol, "action": "SKIP", "detail": "an exit order is already working"})
            continue
        for o in sells:
            broker.cancel(o.id, wait=True)
        still = next((q for q in broker.positions() if q.symbol == p.symbol), None)
        if still is None or still.qty <= 0:
            actions.append({"symbol": p.symbol, "action": "SKIP", "detail": "position closed before the exit (stop filled)"})
            continue
        try:
            order = broker.close_position(p.symbol)
        except Exception as exc:
            detail = f"close failed: {str(exc)[:300]}"
            try:  # put protection back before giving up
                broker.submit_stop(p.symbol, math.floor(still.qty), float(rec["stop_price"]), f"desk-stop-{p.symbol}-{now:%Y%m%d%H%M}-r")
                detail += "; stop re-placed"
            except Exception as exc2:
                detail += f"; STOP NOT RE-PLACED: {str(exc2)[:200]}"
            actions.append({"symbol": p.symbol, "action": "ALERT", "detail": detail})
            continue
        append_event({"event": "EXIT_SUBMITTED", "symbol": p.symbol, "qty": still.qty, "order_id": order.id, "entry_date": rec["date"], "trading_day": day_n}, ledger)
        actions.append({"symbol": p.symbol, "action": "EXIT", "detail": f"day {day_n}: closing {still.qty:g} shares at market"})
    return actions


def main() -> int:
    from broker import AlpacaBroker

    actions = exit_due(AlpacaBroker(), load_limits(), now=now_et())
    print(json.dumps(actions, indent=2))
    return 2 if any(a["action"] == "ALERT" for a in actions) else 0


if __name__ == "__main__":
    sys.exit(main())
