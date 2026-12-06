#!/usr/bin/env python3
"""Read a minute store's QA report and cross-check it (read-only; prints a short summary per ticker).

    python scripts/minute_qa_check.py ~/minute-data/test2008 [--quotes ~/minute-data/quotetest]

Per ticker: coverage (pct_days_missing, longest_missing_run, thin_days, rth_bars_per_day_median),
first regular-hours bar time (09:30 if the source's clock is read right), split decisions, and daily
closes rebuilt from the minute bars against yfinance's daily closes for the same days.
yfinance closes are split-adjusted up to today, so the check is the RATIO store/yfinance: steady (p5 ~ p95)
means the minute data is right; its level is the product of splits after the window that the store
had no reason to apply (e.g. AAPL 2008: 7 x 4 = 28).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from abg.minute.store import read_bars, resample  # noqa: E402

COLS = ["ticker", "first_day", "last_day", "days_missing", "pct_days_missing", "longest_missing_run", "thin_days",
        "rth_bars_per_day_median", "pct_zero_volume", "split_jumps_found", "splits_applied", "split_jumps_unexplained"]


def yf_closes(ticker: str, start, end) -> pd.Series | None:
    try:
        import yfinance as yf
        df = yf.download(ticker, start=str(start), end=(pd.Timestamp(end) + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                         auto_adjust=False, progress=False)
    except Exception as e:  # network or package problems only weaken the check
        print(f"  yfinance {ticker}: {e}")
        return None
    if df is None or df.empty:
        return None
    c = df["Close"]
    c = c.iloc[:, 0] if isinstance(c, pd.DataFrame) else c
    c.index = pd.to_datetime(c.index).tz_localize(None).normalize()
    return c


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("store", type=Path)
    ap.add_argument("--quotes", type=Path, help="a store with quotes_qa.csv")
    a = ap.parse_args()
    qa = pd.read_csv(a.store / "qa_report.csv")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(qa[[c for c in COLS if c in qa]].astype(object).fillna("").to_string(index=False))
    fixes = [c for c in qa if c.startswith("fix_")]
    if fixes:
        print("fixes (rows):", {c[4:]: int(qa[c].fillna(0).sum()) for c in fixes},
              "of", int(qa["rows_raw"].sum()), "raw rows")
    for t in qa["ticker"]:
        bars = read_bars(a.store, t)
        if bars.empty:
            print(f"{t}: no regular-hours bars")
            continue
        first = bars.groupby(bars.index.date).apply(lambda g: g.index[0].strftime("%H:%M")).value_counts()
        d = resample(bars, "1d")
        line = f"{t}: first RTH bar {first.index[0]} on {100 * first.iloc[0] / first.sum():.0f}% of days"
        y = yf_closes(t, d.index[0].date(), d.index[-1].date())
        if y is not None:
            j = pd.concat([d["close"], y], axis=1, keys=["store", "yf"]).dropna()
            r = j["store"] / j["yf"]
            med = r.median()
            near = (abs(r / med - 1) < 0.005).mean()
            line += (f"; close ratio store/yfinance median {med:.4f}, p5 {r.quantile(.05):.4f}, p95 "
                     f"{r.quantile(.95):.4f}; {100 * near:.1f}% of {len(j)} days within 0.5% of it")
        print(line)
    if a.quotes:
        q = pd.read_csv(a.quotes / "quotes_qa.csv")
        print(q.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
