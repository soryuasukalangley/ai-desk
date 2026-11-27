import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

EXEC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EXEC))

from broker import FakeBroker  # noqa: E402
from risk import ET, load_limits  # noqa: E402

MONDAY = date(2026, 11, 30)


def trading_days_from(start: date, n: int) -> set[date]:
    days, d = set(), start
    while len(days) < n:
        if d.weekday() < 5:
            days.add(d)
        d += timedelta(days=1)
    return days


@pytest.fixture
def limits():
    return load_limits()


@pytest.fixture
def broker():
    return FakeBroker(open_days=trading_days_from(MONDAY - timedelta(days=14), 40), refs={"ABC": 41.20, "XYZ": 20.00, "QRS": 10.00, "LMN": 30.00, "DEF": 50.00, "GHI": 60.00})


@pytest.fixture
def ledger(tmp_path):
    return tmp_path / "orders.jsonl"


def at(d: date, hh: int, mm: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=ET)


def ticket(n, symbol, limit, stop, **kw):
    return {"n": n, "symbol": symbol, "side": "buy", "last_close": round(limit / 1.005, 2), "limit_price": limit, "stop_price": stop, "shares": kw.pop("shares", 1), **kw}


def doc(d: date, *tickets):
    return {"date": d.isoformat(), "tickets": list(tickets)}
