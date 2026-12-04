"""Data step for batch 20 (not a trial, reads no returns): download the Daily Treasury Statement tables from fiscaldata
and the Fed liquidity series from FRED, cache them, and print what is there (columns, categories, date range).

  python scripts/laptop_dts_fetch.py
Writes <DAISY_RESEARCH_DATA>/dts/<table>.csv and <DATA>/fred/{WALCL,WTREGEN,RRPONTSYD,WRESBAL}.csv. Research, not advice.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import laptop_data as LD  # noqa: E402

BASE = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/"
TABLES = ["operating_cash_balance", "public_debt_transactions", "deposits_withdrawals_operating_cash"]
FRED = ["WALCL", "WTREGEN", "RRPONTSYD", "WRESBAL"]


def fetch(table: str) -> pd.DataFrame:
    rows, page = [], 1
    while True:
        raw = LD._get(BASE + table, {"page[size]": 10000, "page[number]": page, "sort": "record_date", "format": "json"})
        js = json.loads(raw)
        rows += js.get("data", [])
        tot = int(js.get("meta", {}).get("total-pages", 1))
        if page >= tot:
            break
        page += 1
    return pd.DataFrame(rows)


def main() -> None:
    out = LD.DATA / "dts"
    out.mkdir(parents=True, exist_ok=True)
    rep = {}
    for t in TABLES:
        try:
            df = fetch(t)
            df.to_csv(out / f"{t}.csv", index=False)
            cat = {}
            for c in df.columns:
                if df[c].dtype == object and 1 < df[c].nunique() <= 40 and c != "record_date":
                    cat[c] = sorted(map(str, df[c].unique()))[:40]
            rep[t] = {"rows": len(df), "from": str(df["record_date"].min()), "to": str(df["record_date"].max()),
                      "columns": list(df.columns), "categories": cat}
        except Exception as e:
            rep[t] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
    for s in FRED:
        try:
            x = LD.fred(s, refresh=True)
            rep[s] = {"rows": len(x), "from": str(x.index[0].date()), "to": str(x.index[-1].date())}
        except Exception as e:
            rep[s] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
    (out / "manifest.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
