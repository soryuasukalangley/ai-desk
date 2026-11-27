from conftest import MONDAY, doc, ticket
from risk import REQUIRED_LIMITS, AccountState, check_batch, check_ticket, halt_flags, load_limits, size_position

TODAY = MONDAY.isoformat()


def acct(**kw):
    base = dict(equity=100_000.0, last_equity=100_000.0, is_paper=True)
    base.update(kw)
    return AccountState(**base)


def one(t, a=None, limits=None, ref="auto", flags=(), require_ref=True, slots=None):
    a = a or acct()
    ref_price = t.get("last_close") if ref == "auto" else ref
    return check_ticket(t, a, limits or load_limits(), slots_used=a.slots_used if slots is None else slots, ref_price=ref_price, flags=list(flags), require_ref=require_ref)


def test_limits_file_has_every_key():
    assert REQUIRED_LIMITS <= set(load_limits())


def test_size_is_one_percent_risk_rounded_down(limits):
    # $1,000 risk / $5 per share = 200; cap 10% = $10,000 / $50 = 200
    assert size_position(100_000, 50, 45, limits) == 200
    # $1,000 / $10 = 100, under the cap
    assert size_position(100_000, 50, 40, limits) == 100
    # rounds down: 1000 / 2.22 = 450.45 -> 450, cap 10000 / 33.33 = 300.03 -> 300
    assert size_position(100_000, 33.33, 31.11, limits) == 300


def test_size_capped_by_max_position_pct(limits):
    # tight stop: 1000 / 0.5 = 2000 shares, but 10% cap = 10000 / 50 = 200
    assert size_position(100_000, 50, 49.5, limits) == 200


def test_size_zero_when_stop_not_below_entry(limits):
    assert size_position(100_000, 50, 50, limits) == 0
    assert size_position(100_000, 50, 51, limits) == 0


def test_valid_ticket_passes_and_code_sets_shares():
    v = one(ticket(1, "ABC", 41.40, 39.20, shares=999_999))
    assert v.ok, v.reasons
    assert v.shares == 241  # min(1000 / 2.20 = 454, 10000 / 41.40 = 241)
    assert v.risk_usd == round(241 * 2.20, 2)


def test_stop_above_entry_fails():
    v = one(ticket(1, "ABC", 41.40, 42.00))
    assert not v.ok
    assert any("below limit_price" in r for r in v.reasons)


def test_kill_and_pause_fail_every_ticket(tmp_path):
    (tmp_path / "KILL").write_text("x")
    flags = halt_flags(tmp_path / "KILL", tmp_path / "PAUSE")
    assert flags == ["desk/KILL exists"]
    assert not one(ticket(1, "ABC", 41.40, 39.20), flags=flags).ok


def test_daily_loss_limit_blocks_entries():
    v = one(ticket(1, "ABC", 41.40, 39.20), a=acct(equity=96_900, last_equity=100_000))
    assert not v.ok
    assert any("-3.10% today" in r for r in v.reasons)


def test_already_holding_or_pending_fails():
    assert not one(ticket(1, "ABC", 41.40, 39.20), a=acct(held_symbols={"ABC"})).ok
    assert not one(ticket(1, "ABC", 41.40, 39.20), a=acct(pending_buy_symbols={"ABC"})).ok


def test_limit_too_far_above_broker_reference_fails():
    v = one(ticket(1, "ABC", 45.00, 43.00), ref=41.20)  # 9% above the broker's price
    assert not v.ok
    assert any("above the reference price" in r for r in v.reasons)


def test_missing_reference_fails_closed_when_required():
    assert not one(ticket(1, "ABC", 41.40, 39.20), ref=None, require_ref=True).ok
    assert one(ticket(1, "ABC", 41.40, 39.20), ref=None, require_ref=False).ok


def test_live_paper_mismatch_fails():
    assert not one(ticket(1, "ABC", 41.40, 39.20), a=acct(is_paper=False)).ok


def test_bad_symbol_and_side():
    assert not one(ticket(1, "abc; rm -rf", 41.40, 39.20), ref=None, require_ref=False).ok
    assert not one({**ticket(1, "ABC", 41.40, 39.20), "side": "sell"}).ok


def test_ticket_number_bounds():
    assert not one(ticket(0, "ABC", 41.40, 39.20)).ok
    assert not one(ticket(6, "ABC", 41.40, 39.20)).ok
    assert not one({**ticket(1, "ABC", 41.40, 39.20), "n": True}).ok


def test_batch_counts_earlier_passes_against_max_positions(limits):
    held = {"H1", "H2", "H3", "H4"}  # 4 of 5 slots used
    d = doc(MONDAY, ticket(1, "ABC", 41.40, 39.20), ticket(2, "XYZ", 20.10, 19.00))
    refs = {"ABC": 41.20, "XYZ": 20.00}
    verdicts = check_batch(d, acct(held_symbols=held), limits, today_iso=TODAY, ref_prices=refs, flags=[], require_ref=True)
    assert [v.ok for v in verdicts] == [True, False]
    assert any("max_open_positions" in r for r in verdicts[1].reasons)


def test_batch_rejects_same_symbol_twice(limits):
    d = doc(MONDAY, ticket(1, "ABC", 41.40, 39.20), ticket(2, "ABC", 41.40, 39.50))
    verdicts = check_batch(d, acct(), limits, today_iso=TODAY, ref_prices={"ABC": 41.2}, flags=[], require_ref=True)
    assert [v.ok for v in verdicts] == [True, False]


def test_stale_or_malformed_file_fails_everything(limits):
    stale = doc(MONDAY, ticket(1, "ABC", 41.40, 39.20))
    stale["date"] = "2026-11-27"
    assert not any(v.ok for v in check_batch(stale, acct(), limits, today_iso=TODAY, ref_prices={"ABC": 41.2}, flags=[], require_ref=True))
    dup = doc(MONDAY, ticket(1, "ABC", 41.40, 39.20), ticket(1, "XYZ", 20.10, 19.0))
    assert not any(v.ok for v in check_batch(dup, acct(), limits, today_iso=TODAY, ref_prices={"ABC": 41.2, "XYZ": 20.0}, flags=[], require_ref=True))
