"""Append-only event log at desk/journal/orders.jsonl.

Written only by GitHub Actions. Agents can read it but the guard blocks writes.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from risk import ET, LEDGER_PATH


def append_event(event: dict, path: Path = LEDGER_PATH) -> dict:
    record = {"ts": datetime.now(ET).isoformat(timespec="seconds"), **event}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def read_events(path: Path = LEDGER_PATH) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    events = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            events.append(json.loads(line))
    return events


def latest_placed(events: list[dict]) -> dict[str, dict]:
    """symbol -> most recent PLACED event (entry date, planned stop)."""
    out: dict[str, dict] = {}
    for e in events:
        if e.get("event") == "PLACED":
            out[e["symbol"]] = e
    return out
