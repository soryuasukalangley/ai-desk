#!/usr/bin/env python3
"""Scout's data tool: C-suite open-market purchases from SEC Form 4 filings.

  python desk/tools/form4.py scan [--date YYYY-MM-DD] [--min-value 100000] --out desk/inbox/<today>-form4.json
  python desk/tools/form4.py adv ABC XYZ            # 20-day average daily dollar volume (yfinance)

scan reads the SEC daily form index for the last business day (walking back over
holidays), fetches every Form 4, and keeps transaction code P. It flags batches
(3+ insiders at one issuer on the same day, or similar amounts), purchases that
footnotes tie to an offering or private placement, and 10b5-1 plan trades.
Code filters; Scout judges what's left.

SEC fair access: declare who you are (DESK_CONTACT_EMAIL) and stay under 10 req/s.
https://www.sec.gov/os/accessing-edgar-data
Quant owns this file. It was written against the published Form 4 XML layout and
tested on fixtures; run it on a real day and fix what breaks before trusting it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
SEC = "https://www.sec.gov/Archives/"
MIN_INTERVAL = 0.13  # ~7.7 requests/second, under the SEC's 10/s
INDEX_LINE = re.compile(r"^(?P<form>.+?)\s{2,}(?P<company>.+?)\s{2,}(?P<cik>\d+)\s+(?P<date>\d{8})\s+(?P<file>edgar/data/\S+)\s*$")
CSUITE = re.compile(r"\b(ceo|cfo|coo|chief\s+(executive|financial|operating)\s+officer|president|chair(man|woman|person)?|executive\s+chair)\b", re.I)
NOT_CSUITE = re.compile(r"\b(vice[\s-]+president|v\.?p\.?|svp|evp|avp|vice[\s-]+chair(man|woman|person)?)\b", re.I)
NOT_OPEN_MARKET = re.compile(r"\b(offering|private\s+placement|underwrit\w*|subscription|rights\s+offering|directed\s+share|registered\s+direct|pipe|dividend\s+reinvest\w*|employee\s+stock\s+purchase|espp|drip)\b", re.I)
PLAN = re.compile(r"\b10b5-1\b", re.I)


class Fetcher:
    def __init__(self, contact: str | None = None) -> None:
        contact = contact or os.environ.get("DESK_CONTACT_EMAIL")
        if not contact:
            raise SystemExit("Set DESK_CONTACT_EMAIL (the SEC requires a declared User-Agent with a contact).")
        self.ua = f"ai-desk {contact}"
        self._last = 0.0
        self.requests = 0

    def __call__(self, url: str) -> str | None:
        for attempt in range(4):
            wait = MIN_INTERVAL - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            self.requests += 1
            req = urllib.request.Request(url, headers={"User-Agent": self.ua, "Accept": "*/*"})
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return resp.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return None
                if exc.code in (429, 503):
                    time.sleep(2 ** attempt * 2)
                    continue
                raise
            except urllib.error.URLError:
                time.sleep(2 ** attempt)
        raise RuntimeError(f"giving up on {url}")


def daily_index_url(d: date) -> str:
    return f"{SEC}edgar/daily-index/{d.year}/QTR{(d.month - 1) // 3 + 1}/form.{d:%Y%m%d}.idx"


def parse_index(text: str, forms: tuple[str, ...] = ("4",)) -> list[dict]:
    seen, rows = set(), []
    for line in text.splitlines():
        m = INDEX_LINE.match(line.rstrip())
        if not m or m["form"].strip() not in forms or m["file"] in seen:
            continue
        seen.add(m["file"])
        rows.append({"form": m["form"].strip(), "file": m["file"], "date_filed": m["date"]})
    return rows


def filing_index_url(file: str) -> str:
    """edgar/data/320193/0000320193-26-000123.txt -> the human-readable filing index page."""
    cik = file.split("/")[2]
    acc = file.rsplit("/", 1)[-1].removesuffix(".txt")
    return f"{SEC}edgar/data/{cik}/{acc.replace('-', '')}/{acc}-index.htm"


def _text(el, path: str) -> str:
    node = el.find(path) if el is not None else None
    return (node.text or "").strip() if node is not None and node.text else ""


def _flag(el, path: str) -> bool:
    return _text(el, path).lower() in ("1", "true")


def _num(s: str) -> float | None:
    try:
        return float(s.replace(",", ""))
    except (AttributeError, ValueError):
        return None


def parse_submission(text: str) -> dict | None:
    m = re.search(r"<ownershipDocument>.*?</ownershipDocument>", text, re.S)
    if not m:
        return None
    root = ET.fromstring(m.group(0))
    acc = re.search(r"<ACCEPTANCE-DATETIME>(\d{14})", text)
    accepted = datetime.strptime(acc.group(1), "%Y%m%d%H%M%S").replace(tzinfo=NY).isoformat() if acc else ""
    footnotes = {fn.get("id"): " ".join(fn.itertext()).strip() for fn in root.iter("footnote")}
    owners = []
    for ro in root.findall("reportingOwner"):
        rel = ro.find("reportingOwnerRelationship")
        title = " ".join(x for x in (_text(rel, "officerTitle"), _text(rel, "otherText")) if x)
        owners.append({
            "name": _text(ro, "reportingOwnerId/rptOwnerName"),
            "cik": _text(ro, "reportingOwnerId/rptOwnerCik"),
            "title": title,
            "is_director": _flag(rel, "isDirector"),
            "is_officer": _flag(rel, "isOfficer"),
            "is_ten_pct": _flag(rel, "isTenPercentOwner"),
        })
    plan_box = any((x.text or "").strip().lower() in ("1", "true") for x in root.iter("aff10b5One"))
    txns = []
    for t in root.iter("nonDerivativeTransaction"):
        code = _text(t, "transactionCoding/transactionCode")
        shares = _num(_text(t, "transactionAmounts/transactionShares/value"))
        price = _num(_text(t, "transactionAmounts/transactionPricePerShare/value"))
        ids = [f.get("id") for f in t.iter("footnoteId")]
        txns.append({
            "code": code,
            "date": _text(t, "transactionDate/value"),
            "shares": shares,
            "price": price,
            "acq_disp": _text(t, "transactionAmounts/transactionAcquiredDisposedCode/value"),
            "ownership": _text(t, "ownershipNature/directOrIndirectOwnership/value"),
            "footnotes": [footnotes.get(i, "") for i in ids],
        })
    return {
        "issuer_cik": _text(root, "issuer/issuerCik"),
        "issuer": _text(root, "issuer/issuerName"),
        "ticker": _text(root, "issuer/issuerTradingSymbol").upper(),
        "accepted": accepted,
        "owners": owners,
        "plan_box": plan_box,
        "transactions": txns,
        "all_footnotes": list(footnotes.values()),
    }


def is_csuite(title: str) -> bool:
    if not CSUITE.search(title or ""):
        return False
    stripped = NOT_CSUITE.sub(" ", title)  # "SVP & CFO" stays in; "Vice President" alone drops out
    return bool(CSUITE.search(stripped))


def purchases_from(sub: dict, filing: dict) -> dict | None:
    """One row per filing with code-P buys. Joint filers (an exec plus a trust) are one buyer."""
    buys = [t for t in sub["transactions"] if t["code"] == "P" and t["acq_disp"] in ("A", "") and t["shares"] and t["price"]]
    if not buys or not sub["owners"]:
        return None
    value = sum(t["shares"] * t["price"] for t in buys)
    shares = sum(t["shares"] for t in buys)
    text = " ".join(n for t in buys for n in t["footnotes"]) + " " + " ".join(sub["all_footnotes"])
    flags, notes = [], []
    hit = NOT_OPEN_MARKET.search(text)
    if hit:
        flags.append(f"NOT OPEN MARKET? footnote mentions '{hit.group(0)}'")
    if sub["plan_box"] or PLAN.search(text):
        flags.append("10b5-1 PLAN")
    if any(t["ownership"] == "I" for t in buys):
        notes.append("indirect ownership (trust/LLC/family): read the footnotes")
    primary = next((o for o in sub["owners"] if is_csuite(o["title"])), sub["owners"][0])
    return {
        "ticker": sub["ticker"],
        "issuer": sub["issuer"],
        "issuer_cik": sub["issuer_cik"],
        "insider": primary["name"],
        "reporting_owners": [o["name"] for o in sub["owners"]],
        "title": primary["title"] or ("Director" if primary["is_director"] else "10% owner" if primary["is_ten_pct"] else ""),
        "csuite": is_csuite(primary["title"]),
        "shares": shares,
        "avg_price": round(value / shares, 4),
        "value_usd": round(value, 2),
        "transaction_dates": sorted({t["date"] for t in buys}),
        "accepted": sub["accepted"],
        "date_filed": filing["date_filed"],
        "filing_url": filing_index_url(filing["file"]),
        "flags": flags,
        "notes": notes,
    }


def flag_batches(rows: list[dict]) -> list[dict]:
    """Many insiders, or near-identical amounts, at one issuer on one day: usually a pay plan."""
    by_issuer = defaultdict(list)
    for r in rows:
        by_issuer[(r["issuer_cik"], r["date_filed"])].append(r)
    batches = []
    for (cik, d), group in by_issuer.items():
        insiders = {r["insider"] for r in group}
        values = [r["value_usd"] for r in group]
        similar = len(values) >= 2 and max(values) <= 1.05 * min(values)
        if len(insiders) >= 3 or (len(insiders) >= 2 and similar):
            note = f"BATCH: {len(insiders)} insiders bought {group[0]['ticker']} on {d}" + (" with similar amounts" if similar else "")
            for r in group:
                r["flags"].append(note)
            batches.append({"ticker": group[0]["ticker"], "date_filed": d, "insiders": sorted(insiders), "values": values})
    return batches


def last_business_day(today: date) -> date:
    d = today - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def scan(fetch, *, day: date | None, min_value: float, today: date) -> dict:
    errors = []
    d = day or last_business_day(today)
    index_text = None
    for _ in range(6):  # walk back over holidays
        index_text = fetch(daily_index_url(d))
        if index_text or day:
            break
        d = last_business_day(d)
    if not index_text:
        return {"index_date": d.isoformat(), "index_url": daily_index_url(d), "error": "no daily index found", "form4_filings": 0,
                "purchases_any_insider": 0, "candidates": [], "flagged": [], "batches": [], "errors": []}
    filings = parse_index(index_text)
    rows = []
    for f in filings:
        try:
            text = fetch(SEC + f["file"])
            sub = parse_submission(text) if text else None
            row = purchases_from(sub, f) if sub else None
            if row:
                rows.append(row)
        except Exception as exc:  # one bad filing shouldn't sink the scan
            errors.append(f"{f['file']}: {type(exc).__name__}: {str(exc)[:160]}")
    batches = flag_batches(rows)
    big_csuite = [r for r in rows if r["csuite"] and r["value_usd"] >= min_value]
    return {
        "index_date": d.isoformat(),
        "index_url": daily_index_url(d),
        "form4_filings": len(filings),
        "purchases_any_insider": len(rows),
        "candidates": sorted((r for r in big_csuite if not r["flags"]), key=lambda r: -r["value_usd"]),
        "flagged": sorted((r for r in big_csuite if r["flags"]), key=lambda r: -r["value_usd"]),
        "batches": batches,
        "errors": errors[:50],
    }


def adv(symbols: list[str], days: int = 20) -> dict:
    import yfinance as yf

    out = {}
    for s in symbols:
        hist = yf.Ticker(s).history(period="2mo", auto_adjust=False)
        tail = hist.tail(days)
        out[s] = round(float((tail["Close"] * tail["Volume"]).mean()), 0) if len(tail) else None
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--date", help="index date (default: last business day)")
    s.add_argument("--min-value", type=float, default=100_000)
    s.add_argument("--out")
    a = sub.add_parser("adv")
    a.add_argument("symbols", nargs="+")
    args = ap.parse_args(argv)

    if args.cmd == "adv":
        print(json.dumps(adv([x.upper() for x in args.symbols]), indent=2))
        return 0
    fetch = Fetcher()
    result = scan(fetch, day=date.fromisoformat(args.date) if args.date else None, min_value=args.min_value, today=datetime.now(NY).date())
    result["sec_requests"] = fetch.requests
    text = json.dumps(result, indent=2)
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text + "\n")
    print(json.dumps({k: result.get(k) for k in ("index_date", "form4_filings", "purchases_any_insider")} | {"candidates": len(result["candidates"]), "flagged": len(result["flagged"]), "errors": len(result["errors"])}))
    return 0 if not result.get("error") else 1


if __name__ == "__main__":
    sys.exit(main())
