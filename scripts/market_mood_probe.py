"""Read-only probe for the market mood engine (step 1 of the plan, Dec 5 2026).

    cd ~/abg-next && .venv/bin/python scripts/market_mood_probe.py

Checks what the six layers can draw on, and prints counts and dates only:
  store   which gauge, credit, appetite and breadth series the test site's bar store holds, and from when
  news    the news archive (research/news/news.sqlite): rows, earliest story, rows tagged SPY
  web     whether the server can reach the free sources (Cboe index files, FRED, AAII, NAAIM, CFTC), and how far
          back each goes

Writes nothing, places no trades, prints no keys (none are used). Refuses the live data folder.
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UA = {"User-Agent": "Mozilla/5.0 (research probe)"}

STORE_SYMBOLS = ["SPY", "VIX", "^VIX", "VIX3M", "^VIX3M", "HYG", "LQD", "IEF", "TLT", "IWM", "XLY", "XLP",
                 "GLD", "HG=F", "CPER", "DX-Y.NYB", "UUP", "^TNX"]
BREADTH_DAYS = ["2007-01-03", "2008-01-02", "2015-01-02", "2020-01-02", "2025-01-02"]

WEB = {
    "cboe_vix": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv",
    "cboe_vix3m": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX3M_History.csv",
    "cboe_vvix": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VVIX_History.csv",
    "cboe_skew": "https://cdn.cboe.com/api/global/us_indices/daily_prices/SKEW_History.csv",
    "fred_hy_oas": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2",
    "fred_t10y2y": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y",
    "aaii_xls": "https://www.aaii.com/files/surveys/sentiment.xls",
    "naaim_page": "https://naaim.org/programs/naaim-exposure-index/",
    "cftc_es_first": ("https://publicreporting.cftc.gov/resource/6dca-aqww.json?$select=report_date_as_yyyy_mm_dd"
                      "&$where=cftc_contract_market_code='13874A'&$order=report_date_as_yyyy_mm_dd&$limit=1"),
    "cftc_es_last": ("https://publicreporting.cftc.gov/resource/6dca-aqww.json?$select=report_date_as_yyyy_mm_dd"
                     "&$where=cftc_contract_market_code='13874A'&$order=report_date_as_yyyy_mm_dd%20DESC&$limit=1"),
}


def fetch(url: str) -> tuple[int | str, bytes]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception as e:                                  # noqa: BLE001
        return type(e).__name__, b""


def csv_span(body: bytes) -> dict:
    rows = list(csv.reader(io.StringIO(body.decode("utf-8", "replace"))))
    data = [r for r in rows[1:] if r and r[0][:1].isdigit()]
    if not data:
        return {"rows": 0}
    vals = [r for r in data if len(r) > 1 and r[-1] not in ("", ".")]
    return {"rows": len(data), "first": data[0][0], "last": data[-1][0], "with_value": len(vals)}


def web() -> dict:
    out = {}
    for name, url in WEB.items():
        code, body = fetch(url)
        rec = {"http": code, "bytes": len(body)}
        if body and name.startswith(("cboe", "fred")):
            rec.update(csv_span(body))
        elif body and name.startswith("cftc"):
            try:
                rec["date"] = json.loads(body)[0]["report_date_as_yyyy_mm_dd"][:10]
            except Exception as e:                          # noqa: BLE001
                rec["parse"] = type(e).__name__
        elif body and name == "naaim_page":
            txt = body.decode("utf-8", "replace").lower()
            rec["xlsx_links"] = txt.count(".xlsx")
        elif body and name == "aaii_xls":
            rec["looks_like_xls"] = body[:4] == b"\xd0\xcf\x11\xe0"
        out[name] = rec
    return out


def main() -> None:
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    store = BarStore.from_settings(s)
    cov = store.coverage(STORE_SYMBOLS)
    print(json.dumps({"store": {k: (None if k not in cov else [cov[k].bars, cov[k].first_day, cov[k].last_day])
                                for k in STORE_SYMBOLS}}))
    db = sqlite3.connect(f"file:{store.path}?mode=ro", uri=True) if hasattr(store, "path") else None
    if db is not None:
        b = {d: db.execute("SELECT COUNT(*) FROM bars WHERE day=?", (d,)).fetchone()[0] for d in BREADTH_DAYS}
        nsym = db.execute("SELECT COUNT(*), SUM(delisted) FROM symbols WHERE bars > 0").fetchone()
        memb = db.execute("SELECT COUNT(*) FROM membership").fetchone()[0]
        print(json.dumps({"breadth_names_with_a_bar": b, "symbols": nsym[0], "delisted": nsym[1], "membership_rows": memb}))
    else:
        print(json.dumps({"breadth": "store path not found"}))
    news = data / "research" / "news" / "news.sqlite"
    if news.exists():
        n = sqlite3.connect(f"file:{news}?mode=ro", uri=True)
        rows = n.execute("SELECT source, COUNT(*), MIN(published), MAX(published) FROM items GROUP BY source").fetchall()
        spy = n.execute("SELECT COUNT(*) FROM items WHERE symbols LIKE '%\"SPY\"%' OR symbols LIKE '%SPY,%' OR symbols='SPY'").fetchone()[0]
        print(json.dumps({"news": [list(r) for r in rows], "spy_tagged": spy}))
    else:
        print(json.dumps({"news": "not in data"}))
    print(json.dumps({"dtb3": (data / "research" / "dtb3.csv").exists()}))
    for k, v in web().items():
        print(json.dumps({k: v}))


if __name__ == "__main__":
    main()
