from conftest import MONDAY, at, doc, ticket
from ledger import read_events
from place_order import place_tickets


def test_places_approved_tickets_with_code_sized_shares(broker, limits, ledger):
    d = doc(MONDAY, ticket(1, "ABC", 41.40, 39.20, shares=99_999), ticket(2, "XYZ", 20.10, 19.00))
    res = place_tickets(d, [1], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    assert res[0]["status"] == "PLACED"
    assert res[0]["shares"] == 241  # code decides, not the ticket
    parent = broker.order_by_client_id("desk-2026-11-30-1")
    assert parent.type == "limit" and parent.time_in_force == "day" and parent.order_class == "oto"
    assert [e["event"] for e in read_events(ledger)] == ["PLACED"]
    assert broker.order_by_client_id("desk-2026-11-30-2") is None  # not approved, not placed


def test_second_approval_is_a_no_op(broker, limits, ledger):
    d = doc(MONDAY, ticket(1, "ABC", 41.40, 39.20))
    place_tickets(d, [1], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    res = place_tickets(d, [1], broker, limits, now=at(MONDAY, 9, 6), approved_by="pm", ledger=ledger)
    assert res[0]["status"] == "ALREADY PLACED"
    assert len([o for o in broker.orders() if o.side == "buy"]) == 1


def test_after_cutoff_fails(broker, limits, ledger):
    res = place_tickets(doc(MONDAY, ticket(1, "ABC", 41.40, 39.20)), [1], broker, limits, now=at(MONDAY, 15, 31), approved_by="pm", ledger=ledger)
    assert res[0]["status"] == "FAIL"
    assert any("cutoff" in r for r in res[0]["reasons"])


def test_market_closed_fails(broker, limits, ledger):
    broker.open_days.discard(MONDAY)
    res = place_tickets(doc(MONDAY, ticket(1, "ABC", 41.40, 39.20)), [1], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    assert res[0]["status"] == "FAIL"


def test_kill_flag_blocks_placement(broker, limits, ledger):
    res = place_tickets(doc(MONDAY, ticket(1, "ABC", 41.40, 39.20)), [1], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger, flags=["desk/KILL exists"])
    assert res[0]["status"] == "FAIL"
    assert broker.orders() == []
    assert read_events(ledger)[0]["event"] == "FAILED_RISK_CHECK"


def test_reference_price_comes_from_broker_not_ticket(broker, limits, ledger):
    broker.refs["ABC"] = 30.00  # agent claims last close ~41.19, broker says 30
    res = place_tickets(doc(MONDAY, ticket(1, "ABC", 41.40, 39.20)), [1], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    assert res[0]["status"] == "FAIL"


def test_broker_error_is_recorded_not_retried(broker, limits, ledger):
    broker.fail_next_submit = "insufficient buying power"
    res = place_tickets(doc(MONDAY, ticket(1, "ABC", 41.40, 39.20)), [1], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    assert res[0]["status"] == "BROKER ERROR"
    assert read_events(ledger)[0]["event"] == "BROKER_ERROR"


def test_unknown_ticket_number(broker, limits, ledger):
    res = place_tickets(doc(MONDAY, ticket(1, "ABC", 41.40, 39.20)), [4], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    assert res[0]["status"] == "NO SUCH TICKET"


def test_position_limit_holds_across_approvals(broker, limits, ledger):
    for s in ("H1", "H2", "H3", "H4"):
        broker.add_position(s, 10, 10)
    d = doc(MONDAY, ticket(1, "ABC", 41.40, 39.20), ticket(2, "XYZ", 20.10, 19.00))
    res = place_tickets(d, [1, 2], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    assert [r["status"] for r in res] == ["PLACED", "FAIL"]
