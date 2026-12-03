"""Point-in-time annual fundamentals from SEC EDGAR, for the slow composite score (docs/29, shortlist test 2).

    cd ~/abg-next && .venv/bin/python scripts/edgar_facts.py            # the test copy only; about 5 minutes

For every S&P core stock it reads the company's XBRL facts (data.sec.gov, free, no key) and keeps one small record
per fiscal year: total assets, book equity, gross profit (or revenue and cost), net income, shares outstanding and
public float, each as FIRST filed, with the day the 10-K reached the SEC. A later restatement never replaces the
value the market first saw, and a test may use a record only after its ``filed`` day: that is what makes it point
in time. XBRL starts around 2009 to 2011 for large companies, so earlier years read "not in data".

Writes ``<data>/research/edgar/<SYMBOL>.json`` and ``_index.json``. SEC asks every caller to name itself; the
User-Agent comes from ABG_STOCKS_EDGAR_USER_AGENT (the default names this app, not a person). Research, not advice.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path

ANNUAL_FORMS = {"10-K", "10-K405", "10-KT", "20-F", "40-F"}
TAGS = {"assets": ["Assets"],
        "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
        "gross_profit": ["GrossProfit"],
        "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                    "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet"],
        "cost": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"],
        "net_income": ["NetIncomeLoss", "ProfitLoss"]}
DURATION = {"gross_profit", "revenue", "cost", "net_income"}
PACE_S = 0.15                                              # under SEC's 10 requests a second


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _first_filed(facts: dict, tags: list[str], duration: bool) -> dict:
    """{period end: (filed, value, accession)} from annual reports only, keeping the first filing of each period."""
    out: dict = {}
    for tag in tags:                                       # an earlier tag in the list wins a tie
        for unit, rows in ((facts.get("us-gaap") or {}).get(tag) or {}).get("units", {}).items():
            if unit != "USD":
                continue
            for r in rows:
                if r.get("form") not in ANNUAL_FORMS or r.get("val") is None or not r.get("end") or not r.get("filed"):
                    continue
                if duration and not (r.get("start") and 350 <= _days(r["start"], r["end"]) <= 380):
                    continue
                cur = out.get(r["end"])
                if cur is None or r["filed"] < cur[0]:
                    out[r["end"]] = (r["filed"], float(r["val"]), r.get("accn"))
    return out


def annual_records(cf: dict) -> list[dict]:
    """One record per fiscal year from a companyfacts document, oldest first."""
    facts = cf.get("facts") or {}
    got = {k: _first_filed(facts, tags, k in DURATION) for k, tags in TAGS.items()}
    dei = facts.get("dei") or {}
    by_accn: dict = {}
    for name, key, unit in (("EntityCommonStockSharesOutstanding", "shares", "shares"), ("EntityPublicFloat", "float", "USD")):
        for r in (dei.get(name) or {}).get("units", {}).get(unit, []):
            if r.get("form") in ANNUAL_FORMS and r.get("val") and r.get("accn"):
                d = by_accn.setdefault(r["accn"], {})
                if key not in d:
                    d[key], d[key + "_date"] = float(r["val"]), r.get("end")
    ends = sorted(set(got["net_income"]) | set(got["revenue"]) | set(got["gross_profit"]))
    out = []
    for end in ends:
        base = got["net_income"].get(end) or got["revenue"].get(end) or got["gross_profit"].get(end)
        if base is None or end not in got["assets"]:
            continue                                       # a comparative-only period, or no balance sheet for it
        rec = {"end": end, "filed": max(v[0] for v in (got[k].get(end) for k in TAGS) if v is not None and v[2] == base[2]) if base[2] else base[0]}
        for k in TAGS:
            v = got[k].get(end)
            rec[k] = v[1] if v is not None and v[0] <= rec["filed"] else None
        rec.update(by_accn.get(base[2]) or {})
        out.append(rec)
    return out


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import httpx
    from abg.config import Settings
    from abg.stocks.feeds import EDGAR_UA
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    out = data / "research" / "edgar"
    out.mkdir(parents=True, exist_ok=True)
    store = BarStore.from_settings(s)
    syms = list(Universe.load(store).stocks)
    h = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    t0, index, errors = time.time(), {}, {}
    with httpx.Client(timeout=60.0, headers=h, follow_redirects=True) as cl:
        r = cl.get("https://www.sec.gov/files/company_tickers.json")
        if r.status_code != 200:
            sys.exit(f"SEC refused the ticker list (HTTP {r.status_code}). If it is 403, set ABG_STOCKS_EDGAR_USER_AGENT in .env "
                     "to a name and contact address, then run again")
        cik = {str(v["ticker"]).upper(): int(v["cik_str"]) for v in r.json().values()}
        for i, sym in enumerate(syms):
            c = cik.get(sym) or cik.get(sym.replace(".", "-")) or cik.get(sym.replace("-", "."))
            if c is None:
                errors[sym] = "no CIK for this ticker"
                continue
            f = out / f"{sym}.json"
            if "--refresh" not in sys.argv and f.exists() and time.time() - f.stat().st_mtime < 20 * 86400:
                index[sym] = len(json.loads(f.read_text())["years"])
                continue
            try:
                time.sleep(PACE_S)
                r = cl.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c:010d}.json")
                if r.status_code != 200:
                    errors[sym] = f"HTTP {r.status_code}"
                    continue
                recs = annual_records(r.json())
                f.write_text(json.dumps({"symbol": sym, "cik": c, "fetched": date.today().isoformat(), "years": recs}))
                index[sym] = len(recs)
            except Exception as e:
                errors[sym] = type(e).__name__
            if (i + 1) % 50 == 0:
                print(json.dumps({"done": i + 1, "of": len(syms), "errors": len(errors), "seconds": round(time.time() - t0)}), flush=True)
    (out / "_index.json").write_text(json.dumps({"made": date.today().isoformat(), "years_by_symbol": index, "errors": errors}))
    n = sorted(index.values())
    print(json.dumps({"symbols": len(syms), "stored": len(index), "errors": len(errors), "years_median": n[len(n) // 2] if n else 0,
                      "no_years": sum(1 for v in n if v == 0), "first_errors": dict(list(errors.items())[:8]),
                      "seconds": round(time.time() - t0)}))


if __name__ == "__main__":
    main()
