from datetime import timedelta

from conftest import MONDAY, at, doc, ticket
from exit_due import exit_due
from kill import kill
from ledger import read_events
from place_order import place_tickets
from protect import protect

TUE, WED, THU, FRI = (MONDAY + timedelta(days=i) for i in range(1, 5))
NEXT_MON = MONDAY + timedelta(days=7)


def enter(broker, limits, ledger, symbol="ABC", limit=41.40, stop=39.20):
    place_tickets(doc(MONDAY, ticket(1, symbol, limit, stop)), [1], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    broker.fill(symbol, limit)


def stops(broker, symbol="ABC"):
    return [o for o in broker.open_orders() if o.symbol == symbol and o.side == "sell" and o.type == "stop" and o.status != "held"]


def test_day1_stop_expires_with_day_entry_and_protect_rearms_it(broker, limits, ledger):
    enter(broker, limits, ledger)
    assert len(stops(broker)) == 1  # OTO leg live after the fill
    broker.expire_day_orders()  # close of day 1: the DAY leg expires
    assert stops(broker) == []  # the gap the article's setup leaves open
    actions = protect(broker, now=at(TUE, 9, 7), ledger=ledger)
    assert actions[0]["action"] == "STOP REARMED"
    s = stops(broker)
    assert len(s) == 1 and s[0].time_in_force == "gtc" and s[0].stop_price == 39.20 and s[0].qty == 241


def test_protect_is_a_no_op_when_stop_is_live(broker, limits, ledger):
    enter(broker, limits, ledger)
    assert protect(broker, now=at(MONDAY, 10, 7), ledger=ledger) == []


def test_protect_skips_while_entry_still_working(broker, limits, ledger):
    place_tickets(doc(MONDAY, ticket(1, "ABC", 41.40, 39.20)), [1], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    broker.add_position("ABC", 100, 41.40)  # partial fill while the entry still works
    actions = protect(broker, now=at(MONDAY, 10, 7), ledger=ledger)
    assert actions[0]["action"] == "SKIP"


def test_protect_leaves_a_working_exit_alone(broker, limits, ledger):
    from broker import Order

    enter(broker, limits, ledger)
    broker.expire_day_orders()
    broker._orders.append(Order("x1", "desk-exit-ABC", "ABC", "sell", "market", 241, status="new"))
    assert protect(broker, now=at(TUE, 9, 7), ledger=ledger)[0]["detail"] == "exit order working"
    assert stops(broker) == []


def test_protect_alerts_on_unknown_position(broker, ledger):
    broker.add_position("ZZZ", 10, 5.0)
    assert protect(broker, now=at(TUE, 9, 7), ledger=ledger)[0]["action"] == "ALERT"


def test_exit_waits_until_day_5_then_closes(broker, limits, ledger):
    enter(broker, limits, ledger)
    assert exit_due(broker, limits, now=at(THU, 15, 17), ledger=ledger) == []  # day 4
    actions = exit_due(broker, limits, now=at(FRI, 15, 17), ledger=ledger)  # day 5
    assert actions[0]["action"] == "EXIT"
    assert broker.positions() == []
    assert stops(broker) == []  # stop cancelled before the close, nothing left behind
    assert read_events(ledger)[-1]["event"] == "EXIT_SUBMITTED"


def test_missed_exit_catches_up_next_day(broker, limits, ledger):
    enter(broker, limits, ledger)
    actions = exit_due(broker, limits, now=at(NEXT_MON, 15, 17), ledger=ledger)  # day 6
    assert actions[0]["action"] == "EXIT"


def test_exit_skips_when_market_closed(broker, limits, ledger):
    enter(broker, limits, ledger)
    broker.market_open = False
    assert exit_due(broker, limits, now=at(FRI, 15, 17), ledger=ledger)[0]["action"] == "SKIP"
    assert broker.positions()


def test_exit_ignores_positions_the_desk_did_not_open(broker, limits, ledger):
    broker.add_position("MANUAL", 10, 10)
    assert exit_due(broker, limits, now=at(FRI, 15, 17), ledger=ledger)[0]["detail"] == "not a desk position"


def test_failed_close_puts_the_stop_back(broker, limits, ledger, monkeypatch):
    enter(broker, limits, ledger)

    def boom(symbol):
        raise RuntimeError("halted")

    monkeypatch.setattr(broker, "close_position", boom)
    actions = exit_due(broker, limits, now=at(FRI, 15, 17), ledger=ledger)
    assert actions[0]["action"] == "ALERT" and "stop re-placed" in actions[0]["detail"]
    assert len(stops(broker)) == 1


def test_kill_cancels_entries_but_keeps_stops(broker, limits, ledger, tmp_path):
    enter(broker, limits, ledger)  # ABC filled, stop live
    place_tickets(doc(MONDAY, ticket(2, "XYZ", 20.10, 19.00)), [2], broker, limits, now=at(MONDAY, 9, 6), approved_by="pm", ledger=ledger)
    s = kill(broker, flatten=False, now=at(MONDAY, 10, 0), by="pm", kill_path=tmp_path / "KILL", ledger=ledger)
    assert (tmp_path / "KILL").exists()
    assert not any(o.side == "buy" and o.is_open for o in broker.orders())
    assert len(stops(broker)) == 1
    assert s["positions_left"]


def test_flatten_closes_everything(broker, limits, ledger, tmp_path):
    enter(broker, limits, ledger)
    s = kill(broker, flatten=True, now=at(MONDAY, 10, 0), by="pm", kill_path=tmp_path / "KILL", ledger=ledger)
    assert broker.positions() == [] and broker.open_orders() == []
    assert s["closed"] and not s["errors"]
