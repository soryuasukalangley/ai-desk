import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import form4  # noqa: E402

D = date(2026, 11, 27)  # a Friday
INDEX_URL = form4.daily_index_url(D)


def owner(name, title="", director=0, officer=1, cik="0001"):
    return f"""<reportingOwner><reportingOwnerId><rptOwnerCik>{cik}</rptOwnerCik><rptOwnerName>{name}</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><isDirector>{director}</isDirector><isOfficer>{officer}</isOfficer><isTenPercentOwner>0</isTenPercentOwner><isOther>0</isOther><officerTitle>{title}</officerTitle></reportingOwnerRelationship></reportingOwner>"""


def txn(code, shares, price, ownership="D", fn=""):
    fnref = f'<footnoteId id="{fn}"/>' if fn else ""
    return f"""<nonDerivativeTransaction><securityTitle><value>Common Stock</value></securityTitle><transactionDate><value>2026-11-26</value></transactionDate>
<transactionCoding><transactionFormType>4</transactionFormType><transactionCode>{code}</transactionCode><equitySwapInvolved>0</equitySwapInvolved></transactionCoding>
<transactionAmounts><transactionShares><value>{shares}</value></transactionShares><transactionPricePerShare><value>{price}</value>{fnref}</transactionPricePerShare>
<transactionAcquiredDisposedCode><value>{'A' if code == 'P' else 'D'}</value></transactionAcquiredDisposedCode></transactionAmounts>
<postTransactionAmounts><sharesOwnedFollowingTransaction><value>100000</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
<ownershipNature><directOrIndirectOwnership><value>{ownership}</value></directOrIndirectOwnership></ownershipNature></nonDerivativeTransaction>"""


def submission(ticker, issuer_cik, owners, txns, footnotes="", plan=None, accepted="20261126163015"):
    plan_el = f"<aff10b5One>{plan}</aff10b5One>" if plan is not None else ""
    return f"""<SEC-DOCUMENT>0000-26-1.txt
<SEC-HEADER>
<ACCEPTANCE-DATETIME>{accepted}
CONFORMED SUBMISSION TYPE:	4
</SEC-HEADER>
<DOCUMENT><TYPE>4<TEXT><XML>
<?xml version="1.0"?>
<ownershipDocument><schemaVersion>X0508</schemaVersion><documentType>4</documentType><periodOfReport>2026-11-26</periodOfReport>{plan_el}
<issuer><issuerCik>{issuer_cik}</issuerCik><issuerName>{ticker} Corp</issuerName><issuerTradingSymbol>{ticker.lower()}</issuerTradingSymbol></issuer>
{''.join(owners)}<nonDerivativeTable>{''.join(txns)}</nonDerivativeTable>
<footnotes>{footnotes}</footnotes></ownershipDocument>
</XML></TEXT></DOCUMENT></SEC-DOCUMENT>"""


FILINGS = {
    "edgar/data/111/0000111-26-000001.txt": submission("ABC", "111", [owner("DOE JANE", "Chief Executive Officer")], [txn("P", 10000, 41.20)]),
    "edgar/data/222/0000222-26-000001.txt": submission("XYZ", "222", [owner("A ONE", "CFO")], [txn("P", 6000, 20.0)]),
    "edgar/data/222/0000222-26-000002.txt": submission("XYZ", "222", [owner("B TWO", "Vice President, Sales")], [txn("P", 6000, 20.0)]),
    "edgar/data/222/0000222-26-000003.txt": submission("XYZ", "222", [owner("C THREE", "SVP Operations")], [txn("P", 5900, 20.0)]),
    "edgar/data/333/0000333-26-000001.txt": submission("QRS", "333", [owner("E FIVE", "Chief Financial Officer")], [txn("P", 20000, 10.0, fn="F1")],
                                                       footnotes='<footnote id="F1">Shares purchased in the issuer\'s underwritten public offering.</footnote>'),
    "edgar/data/444/0000444-26-000001.txt": submission("DEF", "444", [owner("F SIX", "CEO")], [txn("S", 50000, 50.0)]),
    "edgar/data/555/0000555-26-000001.txt": submission("LMN", "555", [owner("G SEVEN", "Vice President")], [txn("P", 10000, 30.0)]),
    "edgar/data/666/0000666-26-000001.txt": submission("GHI", "666", [owner("H EIGHT", "President and CEO", cik="9"), owner("EIGHT FAMILY TRUST", "", officer=0, cik="10")],
                                                       [txn("P", 3000, 60.0, ownership="I")]),
    "edgar/data/777/0000777-26-000001.txt": submission("PLN", "777", [owner("I NINE", "COO")], [txn("P", 5000, 40.0)], plan=1),
}


def index_text():
    head = "Description:           Daily Index of EDGAR Dissemination Feed by Form Type\n\n\n"
    head += f"{'Form Type':<12}{'Company Name':<62}{'CIK':<12}{'Date Filed':<12}File Name\n" + "-" * 140 + "\n"
    lines = [f"{'8-K':<12}{'SOMETHING ELSE INC':<62}{'999':<12}{'20261127':<12}edgar/data/999/0000999-26-000001.txt"]
    for f in FILINGS:
        cik = f.split("/")[2]
        lines.append(f"{'4':<12}{'ISSUER ' + cik:<62}{cik:<12}{'20261127':<12}{f}")
        lines.append(f"{'4':<12}{'OWNER OF ' + cik:<62}{'5' + cik:<12}{'20261127':<12}{f}")  # each Form 4 is listed twice
    return head + "\n".join(lines) + "\n"


def fake_fetch(url):
    if url == INDEX_URL:
        return index_text()
    key = url.removeprefix(form4.SEC)
    return FILINGS.get(key)


def run_scan():
    return form4.scan(fake_fetch, day=D, min_value=100_000, today=date(2026, 11, 30))


def test_index_is_parsed_and_deduped():
    rows = form4.parse_index(index_text())
    assert len(rows) == len(FILINGS)
    assert all(r["form"] == "4" for r in rows)


def test_clean_ceo_buy_is_a_candidate():
    res = run_scan()
    tickers = [c["ticker"] for c in res["candidates"]]
    assert tickers == ["ABC", "GHI"] or tickers == ["GHI", "ABC"]
    abc = next(c for c in res["candidates"] if c["ticker"] == "ABC")
    assert abc["value_usd"] == 412_000 and abc["csuite"]
    assert abc["filing_url"].endswith("/edgar/data/111/000011126000001/0000111-26-000001-index.htm")
    assert abc["accepted"].startswith("2026-11-26T16:30:15")


def test_joint_filing_is_one_buyer_with_a_note():
    res = run_scan()
    ghi = next(c for c in res["candidates"] if c["ticker"] == "GHI")
    assert ghi["insider"] == "H EIGHT" and len(ghi["reporting_owners"]) == 2
    assert ghi["value_usd"] == 180_000 and ghi["notes"]


def test_batch_offering_and_plan_are_flagged_not_passed():
    res = run_scan()
    flagged = {r["ticker"]: r["flags"] for r in res["flagged"]}
    assert any("BATCH" in f for f in flagged["XYZ"])
    assert any("NOT OPEN MARKET" in f for f in flagged["QRS"])
    assert "10b5-1 PLAN" in flagged["PLN"]
    assert res["batches"][0]["ticker"] == "XYZ"


def test_sales_and_vice_presidents_are_ignored():
    res = run_scan()
    all_tickers = {r["ticker"] for r in res["candidates"] + res["flagged"]}
    assert "DEF" not in all_tickers and "LMN" not in all_tickers


def test_title_matching():
    assert form4.is_csuite("President & Chief Executive Officer")
    assert form4.is_csuite("SVP & CFO")
    assert form4.is_csuite("Executive Chairman")
    assert not form4.is_csuite("Vice President, Finance")
    assert not form4.is_csuite("Vice Chairman")
    assert not form4.is_csuite("Director")


def test_holiday_walk_back():
    calls = []

    def fetch(url):
        calls.append(url)
        return index_text() if url == INDEX_URL else FILINGS.get(url.removeprefix(form4.SEC))

    res = form4.scan(fetch, day=None, min_value=100_000, today=date(2026, 11, 30))  # Monday -> Friday 11/27
    assert res["index_date"] == "2026-11-27"
    res2 = form4.scan(lambda u: None, day=None, min_value=100_000, today=date(2026, 11, 30))
    assert res2["error"] and res2["candidates"] == []
