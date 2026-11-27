"""Pure risk logic for the desk. No network, no broker calls.

Everything that decides whether an order may reach the market lives here, so it
can be unit-tested and so no agent can talk its way around it. Agents can't edit
this directory (see .claude/hooks/guard.py); you change it by hand.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
LIMITS_PATH = ROOT / "exec" / "limits.json"
KILL_PATH = ROOT / "desk" / "KILL"
PAUSE_PATH = ROOT / "desk" / "PAUSE"
LEDGER_PATH = ROOT / "desk" / "journal" / "orders.jsonl"
TICKETS_DIR = ROOT / "desk" / "tickets"

REQUIRED_LIMITS = {
    "risk_per_trade_pct",
    "max_open_positions",
    "max_position_pct",
    "max_daily_loss_pct",
    "max_tickets_per_day",
    "max_limit_above_ref_pct",
    "hold_days",
    "approval_cutoff_et",
    "paper_only",
}
SYMBOL_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


def load_limits(path: Path = LIMITS_PATH) -> dict:
    limits = json.loads(Path(path).read_text())
    missing = REQUIRED_LIMITS - set(limits)
    if missing:
        raise ValueError(f"limits.json is missing keys: {sorted(missing)}")
    return limits


def now_et() -> datetime:
    return datetime.now(ET)


def parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


def halt_flags(kill_path: Path = KILL_PATH, pause_path: Path = PAUSE_PATH) -> list[str]:
    """Reasons that stop every new entry. Checked on every ticket."""
    flags = []
    if Path(kill_path).exists():
        flags.append("desk/KILL exists")
    if Path(pause_path).exists():
        flags.append("desk/PAUSE exists")
    return flags


@dataclass
class AccountState:
    equity: float
    last_equity: float
    is_paper: bool
    held_symbols: set[str] = field(default_factory=set)
    pending_buy_symbols: set[str] = field(default_factory=set)

    @property
    def slots_used(self) -> int:
        return len(self.held_symbols | self.pending_buy_symbols)


@dataclass
class Verdict:
    n: int
    symbol: str
    ok: bool
    shares: int
    limit_price: float
    stop_price: float
    risk_usd: float
    reasons: list[str]

    def as_dict(self) -> dict:
        return {
            "n": self.n,
            "symbol": self.symbol,
            "verdict": "PASS" if self.ok else "FAIL",
            "shares": self.shares,
            "limit_price": self.limit_price,
            "stop_price": self.stop_price,
            "risk_usd": self.risk_usd,
            "reasons": self.reasons,
        }


def size_position(equity: float, entry: float, stop: float, limits: dict) -> int:
    """shares = equity x risk% / (entry - stop), rounded down, capped by max_position_pct."""
    if equity <= 0 or entry <= 0 or stop <= 0 or stop >= entry:
        return 0
    by_risk = math.floor(equity * limits["risk_per_trade_pct"] / 100 / (entry - stop))
    by_cap = math.floor(equity * limits["max_position_pct"] / 100 / entry)
    return max(0, min(by_risk, by_cap))


def daily_change_pct(acct: AccountState) -> float:
    if acct.last_equity <= 0:
        return 0.0
    return (acct.equity - acct.last_equity) / acct.last_equity * 100


def _num(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def check_ticket(
    ticket: dict,
    acct: AccountState,
    limits: dict,
    *,
    slots_used: int,
    ref_price: float | None,
    flags: list[str],
    require_ref: bool,
) -> Verdict:
    """Every hard limit, in one place. Any reason at all means FAIL."""
    reasons: list[str] = list(flags)
    n = ticket.get("n")
    symbol = str(ticket.get("symbol", "")).upper().strip()
    limit_price = _num(ticket.get("limit_price"))
    stop_price = _num(ticket.get("stop_price"))

    if limits["paper_only"] and not acct.is_paper:
        reasons.append("paper_only is true but the broker connection is not paper")
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        reasons.append("ticket number n must be a positive integer")
    elif n > limits["max_tickets_per_day"]:
        reasons.append(f"ticket n={n} exceeds max_tickets_per_day={limits['max_tickets_per_day']}")
    if ticket.get("side", "buy") != "buy":
        reasons.append("only buy entries are allowed")
    if not SYMBOL_RE.match(symbol):
        reasons.append(f"bad symbol {symbol!r}")
    if limit_price is None or limit_price <= 0:
        reasons.append("limit_price missing or not positive")
    if stop_price is None or stop_price <= 0:
        reasons.append("stop_price missing or not positive")
    if limit_price and stop_price and stop_price >= limit_price:
        reasons.append("stop_price must be below limit_price")

    change = daily_change_pct(acct)
    if change <= -limits["max_daily_loss_pct"]:
        reasons.append(f"account is {change:.2f}% today, past max_daily_loss_pct {limits['max_daily_loss_pct']}%")
    if symbol in acct.held_symbols:
        reasons.append(f"already holding {symbol}")
    if symbol in acct.pending_buy_symbols:
        reasons.append(f"an open buy order already exists for {symbol}")
    if slots_used >= limits["max_open_positions"]:
        reasons.append(f"max_open_positions={limits['max_open_positions']} reached")

    if ref_price is None:
        if require_ref:
            reasons.append("no reference price from broker data (fail closed)")
    elif limit_price:
        cap = ref_price * (1 + limits["max_limit_above_ref_pct"] / 100)
        if limit_price > cap:
            reasons.append(
                f"limit {limit_price:.2f} is more than {limits['max_limit_above_ref_pct']}% "
                f"above the reference price {ref_price:.2f}"
            )

    shares = 0
    if limit_price and stop_price and stop_price < limit_price:
        shares = size_position(acct.equity, limit_price, stop_price, limits)
        if shares < 1:
            reasons.append("position size rounds to 0 shares")
    risk_usd = round(shares * (limit_price - stop_price), 2) if shares else 0.0

    return Verdict(
        n=n if isinstance(n, int) and not isinstance(n, bool) else -1,
        symbol=symbol,
        ok=not reasons,
        shares=shares,
        limit_price=round(limit_price, 2) if limit_price else 0.0,
        stop_price=round(stop_price, 2) if stop_price else 0.0,
        risk_usd=risk_usd,
        reasons=reasons,
    )


def check_doc_basics(doc: dict, today_iso: str, limits: dict) -> list[str]:
    """Problems with the tickets file as a whole. These fail every ticket in it."""
    problems = []
    if doc.get("date") != today_iso:
        problems.append(f"tickets file is dated {doc.get('date')!r}, today is {today_iso}")
    tickets = doc.get("tickets")
    if not isinstance(tickets, list):
        problems.append("tickets must be a list")
        return problems
    numbers = [t.get("n") for t in tickets if isinstance(t, dict)]
    if len(numbers) != len(set(numbers)):
        problems.append("duplicate ticket numbers")
    if len(tickets) > limits["max_tickets_per_day"]:
        problems.append(f"{len(tickets)} tickets exceeds max_tickets_per_day={limits['max_tickets_per_day']}")
    return problems


def check_batch(
    doc: dict,
    acct: AccountState,
    limits: dict,
    *,
    today_iso: str,
    ref_prices: dict[str, float | None],
    flags: list[str],
    require_ref: bool,
    numbers: list[int] | None = None,
) -> list[Verdict]:
    """Check tickets in order, counting earlier passes against position limits."""
    doc_problems = check_doc_basics(doc, today_iso, limits)
    tickets = [t for t in doc.get("tickets", []) if isinstance(t, dict)] if isinstance(doc.get("tickets"), list) else []
    if numbers is not None:
        wanted = set(numbers)
        tickets = [t for t in tickets if t.get("n") in wanted]
    state = AccountState(
        equity=acct.equity,
        last_equity=acct.last_equity,
        is_paper=acct.is_paper,
        held_symbols=set(acct.held_symbols),
        pending_buy_symbols=set(acct.pending_buy_symbols),
    )
    verdicts = []
    for t in tickets:
        symbol = str(t.get("symbol", "")).upper().strip()
        v = check_ticket(
            t,
            state,
            limits,
            slots_used=state.slots_used,
            ref_price=ref_prices.get(symbol),
            flags=flags + doc_problems,
            require_ref=require_ref,
        )
        verdicts.append(v)
        if v.ok:
            state.pending_buy_symbols.add(v.symbol)
    return verdicts
