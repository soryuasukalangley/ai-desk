#!/usr/bin/env python3
"""Place approved tickets. Runs only in GitHub Actions, after the PM's /approve comment.

Each ticket is re-checked against the LIVE paper account and the broker's own last
price right before submission. The share count is recomputed by code; the number
the agent wrote is ignored. One DAY limit buy per ticket, with an OTO stop attached.

    python exec/place_order.py desk/tickets/2026-11-30.json --tickets 1,3 --approved-by you
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from ledger import append_event, read_events
from risk import LEDGER_PATH, SYMBOL_RE, check_doc_basics, check_ticket, halt_flags, load_limits, now_et, parse_hhmm
from risk_check import state_from_broker


def place_tickets(
    doc: dict,
    numbers: list[int],
    broker,
    limits: dict,
    *,
    now: datetime,
    approved_by: str,
    ledger: Path = LEDGER_PATH,
    flags: list[str] | None = None,
) -> list[dict]:
    today = now.date()
    today_iso = today.isoformat()
    problems = list(flags or []) + check_doc_basics(doc, today_iso, limits)
    if now.time() > parse_hhmm(limits["approval_cutoff_et"]):
        problems.append(f"approval arrived after the {limits['approval_cutoff_et']} ET cutoff")
    if today not in broker.trading_days(today, today):
        problems.append("the market is closed today")
    if broker.account().trading_blocked:
        problems.append("the broker account is trading_blocked")

    acct = state_from_broker(broker)
    tickets = {t.get("n"): t for t in doc.get("tickets", []) if isinstance(t, dict)} if isinstance(doc.get("tickets"), list) else {}
    already = {(e.get("date"), e.get("n")) for e in read_events(ledger) if e.get("event") == "PLACED"}

    results = []
    for n in sorted(set(numbers)):
        t = tickets.get(n)
        if t is None:
            results.append({"n": n, "symbol": "", "status": "NO SUCH TICKET", "reasons": []})
            continue
        symbol = str(t.get("symbol", "")).upper().strip()
        if (today_iso, n) in already:
            results.append({"n": n, "symbol": symbol, "status": "ALREADY PLACED", "reasons": []})
            continue

        ref = broker.ref_price(symbol) if SYMBOL_RE.match(symbol) else None
        v = check_ticket(t, acct, limits, slots_used=acct.slots_used, ref_price=ref, flags=problems, require_ref=True)
        if not v.ok:
            append_event({"event": "FAILED_RISK_CHECK", "date": today_iso, "n": n, "symbol": symbol, "reasons": v.reasons, "approved_by": approved_by}, ledger)
            results.append({"n": n, "symbol": symbol, "status": "FAIL", "reasons": v.reasons})
            continue

        cid = f"desk-{today_iso}-{n}"
        try:
            order = broker.submit_entry(symbol, v.shares, v.limit_price, v.stop_price, cid)
        except Exception as exc:  # broker said no: record it, never retry blindly
            reason = f"broker rejected: {str(exc)[:300]}"
            append_event({"event": "BROKER_ERROR", "date": today_iso, "n": n, "symbol": symbol, "reasons": [reason], "approved_by": approved_by}, ledger)
            results.append({"n": n, "symbol": symbol, "status": "BROKER ERROR", "reasons": [reason]})
            continue

        acct.pending_buy_symbols.add(symbol)
        append_event(
            {
                "event": "PLACED",
                "date": today_iso,
                "n": n,
                "symbol": symbol,
                "client_order_id": cid,
                "order_id": order.id,
                "shares": v.shares,
                "limit_price": v.limit_price,
                "stop_price": v.stop_price,
                "risk_usd": v.risk_usd,
                "ref_price": ref,
                "approved_by": approved_by,
            },
            ledger,
        )
        results.append({"n": n, "symbol": symbol, "status": "PLACED", "order_id": order.id, "shares": v.shares, "limit_price": v.limit_price, "stop_price": v.stop_price, "risk_usd": v.risk_usd, "reasons": []})
    return results


def results_markdown(results: list[dict]) -> str:
    if not results:
        return "Nothing to place."
    rows = ["| # | Ticker | Result | Shares | Limit | Stop | Risk $ | Notes |", "|---|---|---|---|---|---|---|---|"]
    for r in results:
        notes = "; ".join(r.get("reasons", [])) or (f"order {r['order_id']}" if r.get("order_id") else "")
        rows.append(
            f"| {r['n']} | {r.get('symbol', '')} | **{r['status']}** | {r.get('shares', '')} | "
            f"{r.get('limit_price', '')} | {r.get('stop_price', '')} | {r.get('risk_usd', '')} | {notes} |"
        )
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tickets")
    ap.add_argument("--tickets", dest="numbers", required=True, help="comma-separated ticket numbers")
    ap.add_argument("--approved-by", required=True)
    args = ap.parse_args(argv)

    from broker import AlpacaBroker

    doc = json.loads(Path(args.tickets).read_text())
    numbers = [int(x) for x in args.numbers.split(",") if x.strip()]
    results = place_tickets(doc, numbers, AlpacaBroker(), load_limits(), now=now_et(), approved_by=args.approved_by, flags=halt_flags())
    print(results_markdown(results))
    return 0 if all(r["status"] == "PLACED" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
