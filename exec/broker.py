"""Broker adapters. AlpacaBroker is the only code in this repo that talks to a broker.

paper=True is hard-coded on purpose. Going live means editing this file yourself,
in a commit you make by hand, never through an agent.
"""
from __future__ import annotations

import os
import time as _time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Protocol

OPEN_STATUSES = {
    "new",
    "accepted",
    "held",
    "partially_filled",
    "pending_new",
    "accepted_for_bidding",
    "pending_replace",
    "pending_review",
    "calculated",
    "pending_cancel",
}
STOP_TYPES = {"stop", "stop_limit", "trailing_stop"}


@dataclass
class Order:
    id: str
    client_order_id: str
    symbol: str
    side: str  # "buy" | "sell"
    type: str  # "market" | "limit" | "stop" | "stop_limit" | "trailing_stop"
    qty: float
    filled_qty: float = 0.0
    filled_avg_price: float | None = None
    limit_price: float | None = None
    stop_price: float | None = None
    status: str = "new"
    order_class: str = "simple"
    time_in_force: str = "day"
    created_at: datetime | None = None
    filled_at: datetime | None = None
    parent_id: str | None = None

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_STATUSES


@dataclass
class Position:
    symbol: str
    qty: float
    avg_entry_price: float
    current_price: float | None = None
    unrealized_pl: float | None = None


@dataclass
class Account:
    equity: float
    last_equity: float
    cash: float
    buying_power: float
    status: str = "ACTIVE"
    trading_blocked: bool = False


class Broker(Protocol):
    is_paper: bool

    def account(self) -> Account: ...
    def positions(self) -> list[Position]: ...
    def open_orders(self) -> list[Order]: ...
    def recent_orders(self, after: datetime) -> list[Order]: ...
    def order_by_client_id(self, client_order_id: str) -> Order | None: ...
    def submit_entry(self, symbol: str, qty: int, limit_price: float, stop_price: float, client_order_id: str) -> Order: ...
    def submit_stop(self, symbol: str, qty: int, stop_price: float, client_order_id: str) -> Order: ...
    def close_position(self, symbol: str) -> Order: ...
    def cancel(self, order_id: str, wait: bool = True) -> None: ...
    def trading_days(self, start: date, end: date) -> list[date]: ...
    def market_is_open(self) -> bool: ...
    def ref_price(self, symbol: str) -> float | None: ...


def _v(x) -> str:
    """Enum or str -> plain lowercase string."""
    if x is None:
        return ""
    return str(getattr(x, "value", x)).lower()


def _f(x) -> float | None:
    return float(x) if x not in (None, "") else None


class AlpacaBroker:
    """Alpaca via alpaca-py. Keys come from the GitHub Actions environment only."""

    is_paper = True  # hard-coded. Live trading = you change this and paper=True below, by hand.

    def __init__(self) -> None:
        from alpaca.data.historical import StockHistoricalDataClient
        from alpaca.trading.client import TradingClient

        key = os.environ["ALPACA_API_KEY"]
        secret = os.environ["ALPACA_SECRET_KEY"]
        self._t = TradingClient(key, secret, paper=True)
        self._d = StockHistoricalDataClient(key, secret)

    # ---- reads -------------------------------------------------------------
    def account(self) -> Account:
        a = self._t.get_account()
        return Account(
            equity=float(a.equity),
            last_equity=float(a.last_equity),
            cash=float(a.cash),
            buying_power=float(a.buying_power),
            status=_v(a.status).upper(),
            trading_blocked=bool(a.trading_blocked or a.account_blocked),
        )

    def positions(self) -> list[Position]:
        return [
            Position(
                symbol=p.symbol,
                qty=float(p.qty),
                avg_entry_price=float(p.avg_entry_price),
                current_price=_f(p.current_price),
                unrealized_pl=_f(p.unrealized_pl),
            )
            for p in self._t.get_all_positions()
        ]

    @staticmethod
    def _order(o) -> Order:
        return Order(
            id=str(o.id),
            client_order_id=o.client_order_id or "",
            symbol=o.symbol or "",
            side=_v(o.side),
            type=_v(o.type or o.order_type),
            qty=float(o.qty or 0),
            filled_qty=float(o.filled_qty or 0),
            filled_avg_price=_f(o.filled_avg_price),
            limit_price=_f(o.limit_price),
            stop_price=_f(o.stop_price),
            status=_v(o.status),
            order_class=_v(o.order_class) or "simple",
            time_in_force=_v(o.time_in_force),
            created_at=o.created_at,
            filled_at=o.filled_at,
        )

    def open_orders(self) -> list[Order]:
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        # nested=False lists OTO stop legs as their own orders.
        req = GetOrdersRequest(status=QueryOrderStatus.OPEN, nested=False, limit=500)
        return [self._order(o) for o in self._t.get_orders(req)]

    def recent_orders(self, after: datetime) -> list[Order]:
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        seen: dict[str, Order] = {}
        cursor = after
        for _ in range(100):  # pages of 500, oldest first
            batch = self._t.get_orders(GetOrdersRequest(status=QueryOrderStatus.ALL, nested=False, limit=500, after=cursor, direction="asc"))
            for o in batch:
                seen[str(o.id)] = self._order(o)
            if len(batch) < 500:
                break
            last = batch[-1]
            cursor = last.submitted_at or last.created_at
        return list(seen.values())

    def order_by_client_id(self, client_order_id: str) -> Order | None:
        from alpaca.common.exceptions import APIError

        try:
            return self._order(self._t.get_order_by_client_id(client_order_id))
        except APIError as exc:
            if getattr(exc, "status_code", None) == 404:
                return None
            raise

    def trading_days(self, start: date, end: date) -> list[date]:
        from alpaca.trading.requests import GetCalendarRequest

        return [c.date for c in self._t.get_calendar(GetCalendarRequest(start=start, end=end))]

    def market_is_open(self) -> bool:
        return bool(self._t.get_clock().is_open)

    def ref_price(self, symbol: str) -> float | None:
        """Latest daily close from the broker's own data feed (not from the agent)."""
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame

        try:
            req = StockBarsRequest(
                symbol_or_symbols=symbol,
                timeframe=TimeFrame.Day,
                start=datetime.now(timezone.utc) - timedelta(days=10),
                feed=DataFeed.IEX,
            )
            bars = self._d.get_stock_bars(req).data.get(symbol, [])
            return float(bars[-1].close) if bars else None
        except Exception:
            return None

    # ---- writes ------------------------------------------------------------
    def submit_entry(self, symbol: str, qty: int, limit_price: float, stop_price: float, client_order_id: str) -> Order:
        """DAY limit buy with a stop attached (OTO). The stop goes live when the entry fills."""
        from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
        from alpaca.trading.requests import LimitOrderRequest, StopLossRequest

        req = LimitOrderRequest(
            symbol=symbol,
            qty=int(qty),
            side=OrderSide.BUY,
            time_in_force=TimeInForce.DAY,
            limit_price=round(float(limit_price), 2),
            order_class=OrderClass.OTO,
            stop_loss=StopLossRequest(stop_price=round(float(stop_price), 2)),
            client_order_id=client_order_id,
        )
        return self._order(self._t.submit_order(req))

    def submit_stop(self, symbol: str, qty: int, stop_price: float, client_order_id: str) -> Order:
        """Stand-alone GTC protective stop, used to re-arm protection after day 1."""
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import StopOrderRequest

        req = StopOrderRequest(
            symbol=symbol,
            qty=int(qty),
            side=OrderSide.SELL,
            time_in_force=TimeInForce.GTC,
            stop_price=round(float(stop_price), 2),
            client_order_id=client_order_id,
        )
        return self._order(self._t.submit_order(req))

    def close_position(self, symbol: str) -> Order:
        """Sell exactly what is held. Never opens a short."""
        return self._order(self._t.close_position(symbol))

    def cancel(self, order_id: str, wait: bool = True) -> None:
        self._t.cancel_order_by_id(order_id)
        if not wait:
            return
        deadline = _time.time() + 15
        while _time.time() < deadline:
            status = _v(self._t.get_order_by_id(order_id).status)
            if status not in OPEN_STATUSES:
                return
            _time.sleep(0.5)
        raise TimeoutError(f"order {order_id} still open 15s after cancel")


@dataclass
class FakeBroker:
    """In-memory broker for tests and dry runs. Mimics the parts of Alpaca the desk relies on."""

    equity: float = 100_000.0
    last_equity: float = 100_000.0
    is_paper: bool = True
    open_days: set[date] = field(default_factory=set)
    market_open: bool = True
    refs: dict[str, float] = field(default_factory=dict)
    trading_blocked: bool = False
    _orders: list[Order] = field(default_factory=list)
    _positions: dict[str, Position] = field(default_factory=dict)
    _n: int = 0
    fail_next_submit: str | None = None

    # ---- test helpers --------------------------------------------------------
    def _id(self) -> str:
        self._n += 1
        return f"o{self._n}"

    def add_position(self, symbol: str, qty: float, price: float) -> None:
        self._positions[symbol] = Position(symbol, qty, price, price)

    def fill(self, symbol: str, price: float, when: datetime | None = None) -> None:
        """Fill the open buy for symbol and activate its held stop leg."""
        for o in self._orders:
            if o.symbol == symbol and o.side == "buy" and o.is_open:
                o.status, o.filled_qty, o.filled_avg_price, o.filled_at = "filled", o.qty, price, when or datetime.now(timezone.utc)
                self.add_position(symbol, o.qty, price)
                for leg in self._orders:
                    if leg.parent_id == o.id and leg.status == "held":
                        leg.status = "new"

    def expire_day_orders(self) -> None:
        """End of day: DAY orders expire. OTO legs inherit the parent's DAY time-in-force."""
        for o in self._orders:
            if o.is_open and o.time_in_force == "day":
                o.status = "expired"

    def trigger_stop(self, symbol: str, price: float, when: datetime | None = None) -> None:
        for o in self._orders:
            if o.symbol == symbol and o.side == "sell" and o.type in STOP_TYPES and o.status in ("new", "accepted"):
                o.status, o.filled_qty, o.filled_avg_price, o.filled_at = "filled", o.qty, price, when or datetime.now(timezone.utc)
                self._positions.pop(symbol, None)

    def orders(self) -> list[Order]:
        return list(self._orders)

    # ---- Broker interface ----------------------------------------------------
    def account(self) -> Account:
        return Account(self.equity, self.last_equity, self.equity, self.equity * 2, "ACTIVE", self.trading_blocked)

    def positions(self) -> list[Position]:
        return list(self._positions.values())

    def open_orders(self) -> list[Order]:
        return [o for o in self._orders if o.is_open]

    def recent_orders(self, after: datetime) -> list[Order]:
        return list(self._orders)

    def order_by_client_id(self, client_order_id: str) -> Order | None:
        return next((o for o in self._orders if o.client_order_id == client_order_id), None)

    def _check_submit(self, client_order_id: str) -> None:
        if self.fail_next_submit:
            msg, self.fail_next_submit = self.fail_next_submit, None
            raise RuntimeError(msg)
        if any(o.client_order_id == client_order_id for o in self._orders):
            raise ValueError("client_order_id must be unique")

    def submit_entry(self, symbol, qty, limit_price, stop_price, client_order_id) -> Order:
        self._check_submit(client_order_id)
        parent = Order(self._id(), client_order_id, symbol, "buy", "limit", qty, limit_price=limit_price, order_class="oto", time_in_force="day")
        leg = Order(self._id(), f"{client_order_id}-leg", symbol, "sell", "stop", qty, stop_price=stop_price, status="held", order_class="oto", time_in_force="day", parent_id=parent.id)
        self._orders += [parent, leg]
        return parent

    def submit_stop(self, symbol, qty, stop_price, client_order_id) -> Order:
        self._check_submit(client_order_id)
        o = Order(self._id(), client_order_id, symbol, "sell", "stop", qty, stop_price=stop_price, time_in_force="gtc")
        self._orders.append(o)
        return o

    def close_position(self, symbol: str) -> Order:
        pos = self._positions.get(symbol)
        if pos is None:
            raise ValueError(f"no position in {symbol}")
        held = sum(o.qty - o.filled_qty for o in self._orders if o.symbol == symbol and o.side == "sell" and o.is_open)
        if held > 0:
            raise ValueError("insufficient qty available (shares held by open orders)")
        o = Order(self._id(), f"close-{symbol}-{self._n}", symbol, "sell", "market", pos.qty, filled_qty=pos.qty, filled_avg_price=self.refs.get(symbol, pos.avg_entry_price), status="filled", filled_at=datetime.now(timezone.utc))
        self._orders.append(o)
        self._positions.pop(symbol)
        return o

    def cancel(self, order_id: str, wait: bool = True) -> None:
        for o in self._orders:
            if o.id == order_id and o.is_open:
                o.status = "canceled"
                for leg in self._orders:  # cancelling an OTO parent cancels its legs
                    if leg.parent_id == o.id and leg.is_open:
                        leg.status = "canceled"

    def trading_days(self, start: date, end: date) -> list[date]:
        return sorted(d for d in self.open_days if start <= d <= end)

    def market_is_open(self) -> bool:
        return self.market_open

    def ref_price(self, symbol: str) -> float | None:
        return self.refs.get(symbol)
