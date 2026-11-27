import csv
import json
from datetime import timedelta

from conftest import MONDAY, at, doc, ticket
from desk_command import parse, run
from ledger import append_event
from log_day import build_trades, write_trades
from place_order import place_tickets
from render_issue import brief_body, defang


def test_parse_commands():
    assert parse("/approve 1 3") == ("approve", [1, 3])
    assert parse("/approve 1, 3 and 2\nthanks") == ("approve", [1, 2, 3])
    assert parse("  \n/KILL") == ("kill", [])
    assert parse("approve 1") is None
    assert parse("looks good! /approve 1") is None  # command must start the comment


def make_root(tmp_path, d):
    (tmp_path / "desk" / "tickets").mkdir(parents=True)
    (tmp_path / "desk" / "journal").mkdir(parents=True)
    (tmp_path / "desk" / "tickets" / f"{d.isoformat()}.json").write_text(json.dumps(doc(d, ticket(1, "ABC", 41.40, 39.20))))
    return tmp_path


def test_approve_only_todays_brief(broker, limits, tmp_path):
    root = make_root(tmp_path, MONDAY)
    title = f"Desk brief {MONDAY.isoformat()}"
    out = run("approve", [1], title=title, broker=broker, root=root, now=at(MONDAY + timedelta(days=1), 9, 5), actor="pm", limits=limits)
    assert "Only today's tickets" in out
    out = run("approve", [1], title=title, broker=broker, root=root, now=at(MONDAY, 9, 5), actor="pm", limits=limits)
    assert "**PLACED**" in out


def test_pause_resume_kill_unkill(broker, limits, tmp_path):
    root = make_root(tmp_path, MONDAY)
    kw = dict(title="x", broker=broker, root=root, now=at(MONDAY, 9, 0), actor="pm", limits=limits)
    run("pause", [], **kw)
    assert (root / "desk" / "PAUSE").exists()
    out = run("approve", [1], **{**kw, "title": f"Desk brief {MONDAY.isoformat()}", "now": at(MONDAY, 9, 5)})
    assert "desk/PAUSE exists" in out
    run("resume", [], **kw)
    assert not (root / "desk" / "PAUSE").exists()
    run("kill", [], **kw)
    assert (root / "desk" / "KILL").exists()
    run("unkill", [], **kw)
    assert not (root / "desk" / "KILL").exists()
    assert "Equity" in run("status", [], **kw)


def test_trades_csv_records_fills_rejections_and_r(broker, limits, tmp_path):
    tickets_dir = tmp_path / "tickets"
    tickets_dir.mkdir()
    ledger = tmp_path / "orders.jsonl"
    d = doc(MONDAY, ticket(1, "ABC", 41.40, 39.20), ticket(2, "XYZ", 20.10, 19.00), ticket(3, "QRS", 10.05, 9.50))
    (tickets_dir / f"{MONDAY.isoformat()}.json").write_text(json.dumps(d))
    place_tickets(d, [1], broker, limits, now=at(MONDAY, 9, 5), approved_by="pm", ledger=ledger)
    append_event({"event": "FAILED_RISK_CHECK", "date": MONDAY.isoformat(), "n": 3, "symbol": "QRS", "reasons": ["x"]}, ledger)
    broker.fill("ABC", 41.40, when=at(MONDAY, 9, 31))
    broker.trigger_stop("ABC", 39.10, when=at(MONDAY + timedelta(days=2), 11, 0))

    rows = build_trades(broker, limits, now=at(MONDAY + timedelta(days=3), 16, 37), tickets_dir=tickets_dir, ledger=ledger)
    by_n = {r["n"]: r for r in rows}
    assert by_n[1]["outcome"] == "FILLED" and by_n[1]["exit_reason"] == "STOP"
    assert by_n[1]["pnl_r"] == f"{(39.10 - 41.40) / (41.40 - 39.20):.2f}"
    assert by_n[2]["outcome"] == "REJECTED BY ME"
    assert by_n[3]["outcome"] == "FAILED RISK CHECK"

    out = tmp_path / "trades.csv"
    write_trades(rows, out)
    assert len(list(csv.DictReader(out.open()))) == 3


def test_issue_body_defangs_mentions(tmp_path):
    assert defang("ping @someone and email a@b.c") == "ping @​someone and email a@​b.c"
    (tmp_path / "desk" / "inbox").mkdir(parents=True)
    (tmp_path / "desk" / "tickets").mkdir(parents=True)
    (tmp_path / "desk" / "inbox" / "2026-11-30-brief.md").write_text("Saw 3, killed 2, want 1. cc @attacker")
    (tmp_path / "desk" / "tickets" / "2026-11-30.json").write_text(json.dumps(doc(MONDAY, ticket(1, "ABC", 41.40, 39.20, thesis="CEO bought | $412K"))))
    body, n = brief_body("2026-11-30", root=tmp_path)
    assert n == 1 and "@attacker" not in body and "/approve 1 3" in body
