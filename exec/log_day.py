#!/usr/bin/env python3
"""Rebuild desk/journal/trades.csv from tickets, the ledger and the broker's own fills.

Deterministic on purpose: the Journal agent analyses this file but never writes it,
so the numbers you judge the strategy on can't be "improved" by a model.
One row per ticket: FILLED / NOT FILLED / WORKING / REJECTED BY ME / FAILED RISK CHECK /
BROKER ERROR / AWAITING APPROVAL. P&L in R = (exit - entry) / (entry - planned stop).
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from broker import STOP_TYPES
from ledger import read_events
from risk import LEDGER_PATH, ROOT, TICKETS_DIR, load_limits, now_et, parse_hhmm

TRADES_PATH = ROOT / "desk" / "journal" / "trades.csv"
COLUMNS = ["date", "n", "ticker", "outcome", "shares", "entry", "stop", "exit", "exit_reason", "pnl_usd", "pnl_r", "client_order_id"]


def build_trades(broker, limits: dict, *, now: datetime, tickets_dir: Path = TICKETS_DIR, ledger: Path = LEDGER_PATH, lookback_days: int = 180) -> list[dict]:
    events = read_events(ledger)
    placed = {(e["date"], e["n"]): e for e in events if e.get("event") == "PLACED"}
    failed = {(e["date"], e["n"]): e for e in events if e.get("event") == "FAILED_RISK_CHECK"}
    broker_err = {(e["date"], e["n"]): e for e in events if e.get("event") == "BROKER_ERROR"}
    today_iso = now.date().isoformat()
    past_cutoff = now.time() > parse_hhmm(limits["approval_cutoff_et"])

    sells = defaultdict(list)
    by_cid = {}
    for o in broker.recent_orders(after=now - timedelta(days=lookback_days + 10)):
        by_cid[o.client_order_id] = o
        if o.side == "sell" and o.filled_qty > 0 and o.filled_at:
            sells[o.symbol].append(o)
    for s in sells.values():
        s.sort(key=lambda o: o.filled_at)
    used: dict[str, int] = defaultdict(int)  # per symbol: index of the next unused sell fill

    rows = []
    for path in sorted(Path(tickets_dir).glob("*.json")):
        try:
            doc = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        d = doc.get("date", path.stem)
        for t in doc.get("tickets", []):
            if not isinstance(t, dict):
                continue
            key = (d, t.get("n"))
            row = dict.fromkeys(COLUMNS, "")
            row.update(date=d, n=t.get("n"), ticker=str(t.get("symbol", "")).upper(), stop=t.get("stop_price", ""))
            if key in placed:
                rec = placed[key]
                row.update(client_order_id=rec["client_order_id"], stop=rec["stop_price"])
                o = by_cid.get(rec["client_order_id"]) or broker.order_by_client_id(rec["client_order_id"])
                if o is None:
                    row["outcome"] = "UNKNOWN"
                elif o.filled_qty > 0:
                    entry, qty = float(o.filled_avg_price), float(o.filled_qty)
                    row.update(outcome="FILLED", shares=f"{qty:g}", entry=f"{entry:.2f}")
                    got, notional, kinds = 0.0, 0.0, set()
                    fills = sells[row["ticker"]]
                    while used[row["ticker"]] < len(fills) and got < qty:
                        s = fills[used[row["ticker"]]]
                        if s.filled_at <= o.filled_at:
                            used[row["ticker"]] += 1
                            continue
                        take = min(s.filled_qty, qty - got)
                        got += take
                        notional += take * float(s.filled_avg_price)
                        kinds.add("STOP" if s.type in STOP_TYPES else "TIME")
                        used[row["ticker"]] += 1
                    if got >= qty:
                        exit_px = notional / got
                        risk_per_share = entry - float(rec["stop_price"])
                        row.update(
                            exit=f"{exit_px:.2f}",
                            exit_reason="/".join(sorted(kinds)),
                            pnl_usd=f"{(exit_px - entry) * qty:.2f}",
                            pnl_r=f"{(exit_px - entry) / risk_per_share:.2f}" if risk_per_share > 0 else "",
                        )
                    else:
                        row["exit_reason"] = "OPEN"
                elif o.status in ("canceled", "expired", "rejected", "done_for_day"):
                    row["outcome"] = "NOT FILLED"
                else:
                    row["outcome"] = "WORKING"
            elif key in failed:
                row["outcome"] = "FAILED RISK CHECK"
            elif key in broker_err:
                row["outcome"] = "BROKER ERROR"
            elif d < today_iso or (d == today_iso and past_cutoff):
                row["outcome"] = "REJECTED BY ME"
            else:
                row["outcome"] = "AWAITING APPROVAL"
            rows.append(row)
    return rows


def write_trades(rows: list[dict], path: Path = TRADES_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    from broker import AlpacaBroker

    rows = build_trades(AlpacaBroker(), load_limits(), now=now_et())
    write_trades(rows)
    print(f"wrote {len(rows)} rows to {TRADES_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
