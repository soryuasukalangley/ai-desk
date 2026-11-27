#!/usr/bin/env python3
"""Write desk/state/account.json: the only view of the broker that agents get.

Runs in GitHub Actions before the morning chain. Agents size tickets from this file;
the live check at approval time is what actually gates orders.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from risk import ROOT, now_et

STATE_PATH = ROOT / "desk" / "state" / "account.json"


def snapshot(broker, *, now: datetime) -> dict:
    today = now.date()
    a = broker.account()
    return {
        "as_of": now.isoformat(timespec="seconds"),
        "date": today.isoformat(),
        "is_trading_day": today in broker.trading_days(today, today),
        "is_paper": broker.is_paper,
        "equity": a.equity,
        "last_equity": a.last_equity,
        "cash": a.cash,
        "buying_power": a.buying_power,
        "trading_blocked": a.trading_blocked,
        "positions": [
            {"symbol": p.symbol, "qty": p.qty, "avg_entry_price": p.avg_entry_price, "current_price": p.current_price, "unrealized_pl": p.unrealized_pl}
            for p in broker.positions()
        ],
        "open_orders": [
            {"symbol": o.symbol, "side": o.side, "type": o.type, "qty": o.qty, "limit_price": o.limit_price, "stop_price": o.stop_price, "status": o.status}
            for o in broker.open_orders()
        ],
    }


def main() -> int:
    from broker import AlpacaBroker

    snap = snapshot(AlpacaBroker(), now=now_et())
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(snap, indent=2) + "\n")
    print(json.dumps({k: snap[k] for k in ("as_of", "is_trading_day", "equity")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
