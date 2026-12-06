#!/usr/bin/env python3
"""Half-spread (bps) at chosen fill minutes, from a quote store - report only, read-only.

    python scripts/spread_at_fills.py ~/minute-data/quotes3x UPRO,TQQQ,SPXU,SQQQ
    python scripts/spread_at_fills.py ~/minute-data/store SPY --minutes 0,30 --from 10:00 --to 15:30

Reads the staged per-day quote files directly (<store>/_qstaging), so it works while a download is
still running. Per ticker and year: fills sampled, median and p90 of spread_bps_twa / 2 at the bars
starting on the given minutes of the hour between --from and --to (ET, inclusive).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

NY = "America/New_York"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("store", type=Path)
    ap.add_argument("tickers")
    ap.add_argument("--minutes", default="0,30")
    ap.add_argument("--from", dest="start", default="10:00")
    ap.add_argument("--to", dest="end", default="15:30")
    a = ap.parse_args()
    root = a.store.expanduser()
    mins_ok = [int(x) for x in a.minutes.split(",")]
    lo = int(a.start[:2]) * 60 + int(a.start[3:])
    hi = int(a.end[:2]) * 60 + int(a.end[3:])
    rows = []
    for t in [x.strip().upper() for x in a.tickers.split(",") if x.strip()]:
        files = sorted((root / "_qstaging" / t).glob("*.parquet"))
        parts = [f for f in (pd.read_parquet(p) for p in files) if len(f)]
        if not parts:
            rows.append((t, "all", 0, None, None, 0))
            continue
        q = pd.concat(parts, ignore_index=True)
        et = pd.to_datetime(q["ts"], utc=True).dt.tz_convert(NY)
        m = et.dt.hour * 60 + et.dt.minute
        pick = et.dt.minute.isin(mins_ok) & (m >= lo) & (m <= hi)
        h = (q.loc[pick, "spread_bps_twa"] / 2).set_axis(et[pick].values)
        for y, g in h.groupby(pd.DatetimeIndex(h.index).year):
            rows.append((t, y, len(g), round(g.median(), 2), round(g.quantile(.9), 2), None))
        rows.append((t, "all", len(h), round(h.median(), 2), round(h.quantile(.9), 2), len(parts)))
    out = pd.DataFrame(rows, columns=["ticker", "year", "fills", "half_spread_bps_median", "p90", "days"])
    print(out.astype(object).where(out.notna(), "").to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
