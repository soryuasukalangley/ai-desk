"""Exercise AlpacaBroker against a stub client so API misuse fails here, not at the broker."""
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("alpaca")

import broker as broker_mod  # noqa: E402


@pytest.fixture
def ab(monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY", "PKTEST")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "secret")
    b = broker_mod.AlpacaBroker()
    sent = []

    def order(**kw):
        base = dict(id="1", client_order_id="c", symbol="ABC", side="buy", type="limit", order_type="limit", qty="10", filled_qty="0",
                    filled_avg_price=None, limit_price=None, stop_price=None, status="new", order_class="oto", time_in_force="day",
                    created_at=datetime.now(timezone.utc), filled_at=None)
        base.update(kw)
        return SimpleNamespace(**base)

    stub = SimpleNamespace(
        submit_order=lambda req: sent.append(req) or order(),
        get_orders=lambda req: sent.append(req) or [order()],
        get_calendar=lambda req: sent.append(req) or [SimpleNamespace(date=date(2026, 11, 30))],
        get_clock=lambda: SimpleNamespace(is_open=True),
        close_position=lambda symbol: order(side="sell", type="market"),
        cancel_order_by_id=lambda oid: None,
        get_order_by_id=lambda oid: order(status="canceled"),
    )
    b._t = stub
    b._d = SimpleNamespace(get_stock_bars=lambda req: SimpleNamespace(data={"ABC": [SimpleNamespace(close=41.2)]}))
    return b, sent


def test_paper_is_hard_coded():
    assert broker_mod.AlpacaBroker.is_paper is True


def test_entry_is_day_limit_with_oto_stop(ab):
    b, sent = ab
    b.submit_entry("ABC", 241, 41.404, 39.2, "desk-2026-11-30-1")
    req = sent[-1].model_dump(exclude_none=True)
    assert req["type"].value == "limit" and req["time_in_force"].value == "day"
    assert req["order_class"].value == "oto" and req["stop_loss"] == {"stop_price": 39.2}
    assert req["limit_price"] == 41.4 and req["qty"] == 241 and req["client_order_id"] == "desk-2026-11-30-1"


def test_rearmed_stop_is_gtc(ab):
    b, sent = ab
    b.submit_stop("ABC", 241, 39.2, "desk-stop-ABC-1")
    req = sent[-1].model_dump(exclude_none=True)
    assert req["type"].value == "stop" and req["time_in_force"].value == "gtc" and req["side"].value == "sell"


def test_order_history_pages_past_500(ab):
    b, sent = ab
    t0 = datetime(2026, 6, 1, tzinfo=timezone.utc)

    def mk(i):
        ts = t0.replace(minute=0) + __import__("datetime").timedelta(minutes=i)
        return SimpleNamespace(id=f"id{i}", client_order_id=f"c{i}", symbol="ABC", side="sell", type="market", order_type="market", qty="1",
                               filled_qty="1", filled_avg_price="10", limit_price=None, stop_price=None, status="filled", order_class="simple",
                               time_in_force="day", created_at=ts, submitted_at=ts, filled_at=ts)

    pages = [[mk(i) for i in range(500)], [mk(i) for i in range(499, 503)]]  # overlap of one id across pages
    b._t.get_orders = lambda req: sent.append(req) or pages.pop(0)
    orders = b.recent_orders(after=t0)
    assert len(orders) == 503 and len({o.id for o in orders}) == 503
    assert sent[-1].after == mk(499).submitted_at  # second page starts after the last one seen


def test_reads_validate(ab):
    b, sent = ab
    assert b.open_orders()[0].symbol == "ABC"
    assert b.recent_orders(after=datetime(2026, 11, 1, tzinfo=timezone.utc))
    assert b.trading_days(date(2026, 11, 30), date(2026, 11, 30)) == [date(2026, 11, 30)]
    assert b.ref_price("ABC") == 41.2
    assert b.market_is_open()
    b.cancel("1", wait=True)
    assert b.close_position("ABC").side == "sell"
