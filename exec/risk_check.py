#!/usr/bin/env python3
"""Check a tickets file against exec/limits.json. Prints PASS/FAIL per ticket, exits 1 on any FAIL.

  Offline (agents use this as a pre-check; no broker, no keys):
    python exec/risk_check.py desk/tickets/2026-11-30.json --offline desk/state/account.json

  Live (GitHub Actions; reads the paper account and the broker's own prices):
    python exec/risk_check.py desk/tickets/2026-11-30.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from risk import AccountState, check_batch, halt_flags, load_limits, now_et


def state_from_snapshot(path: Path) -> AccountState:
    snap = json.loads(Path(path).read_text())
    return AccountState(
        equity=float(snap["equity"]),
        last_equity=float(snap["last_equity"]),
        is_paper=bool(snap.get("is_paper", False)),
        held_symbols={p["symbol"] for p in snap.get("positions", []) if float(p.get("qty", 0)) > 0},
        pending_buy_symbols={o["symbol"] for o in snap.get("open_orders", []) if o.get("side") == "buy"},
    )


def state_from_broker(broker) -> AccountState:
    a = broker.account()
    return AccountState(
        equity=a.equity,
        last_equity=a.last_equity,
        is_paper=broker.is_paper,
        held_symbols={p.symbol for p in broker.positions() if p.qty > 0},
        pending_buy_symbols={o.symbol for o in broker.open_orders() if o.side == "buy"},
    )


def format_verdicts(verdicts) -> str:
    lines = []
    for v in verdicts:
        head = f"#{v.n} {v.symbol}: {'PASS' if v.ok else 'FAIL'}"
        if v.ok:
            head += f"  shares={v.shares} limit={v.limit_price:.2f} stop={v.stop_price:.2f} risk=${v.risk_usd:,.2f}"
        lines.append(head)
        lines.extend(f"    - {r}" for r in v.reasons)
    return "\n".join(lines) if lines else "no tickets"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tickets")
    ap.add_argument("--offline", metavar="ACCOUNT_JSON", help="use a snapshot instead of the live broker")
    ap.add_argument("--tickets", dest="numbers", help="comma-separated ticket numbers (default: all)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = ap.parse_args(argv)

    limits = load_limits()
    doc = json.loads(Path(args.tickets).read_text())
    numbers = [int(x) for x in args.numbers.split(",")] if args.numbers else None
    today = now_et().date().isoformat()

    if args.offline:
        acct = state_from_snapshot(Path(args.offline))
        # Offline the reference price is the ticket's own last_close: a pre-check, not the gate.
        refs = {str(t.get("symbol", "")).upper(): t.get("last_close") for t in doc.get("tickets", []) if isinstance(t, dict)}
        refs = {k: float(v) for k, v in refs.items() if isinstance(v, (int, float))}
        verdicts = check_batch(doc, acct, limits, today_iso=today, ref_prices=refs, flags=halt_flags(), require_ref=False, numbers=numbers)
    else:
        from broker import AlpacaBroker

        broker = AlpacaBroker()
        acct = state_from_broker(broker)
        symbols = {str(t.get("symbol", "")).upper() for t in doc.get("tickets", []) if isinstance(t, dict)}
        refs = {s: broker.ref_price(s) for s in symbols}
        verdicts = check_batch(doc, acct, limits, today_iso=today, ref_prices=refs, flags=halt_flags(), require_ref=True, numbers=numbers)

    if args.json:
        print(json.dumps([v.as_dict() for v in verdicts], indent=2))
    else:
        print(format_verdicts(verdicts))
    return 0 if all(v.ok for v in verdicts) else 1  # an empty tickets file is a valid "no trade" day


if __name__ == "__main__":
    sys.exit(main())
