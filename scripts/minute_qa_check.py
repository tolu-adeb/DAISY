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
    ap.add_argument("--summary", action="store_true", help="whole-store summary + a random sample checked vs yfinance")
    ap.add_argument("--sample", type=int, default=20)
    ap.add_argument("--clean-list", action="store_true",
                    help="write <store>/clean_tickers.txt: <=10%% days missing and no unexplained price jump")
    a = ap.parse_args()
    a.store = a.store.expanduser()                # "~/..." passed through a shell variable is not expanded
    a.quotes = a.quotes.expanduser() if a.quotes else None
    qa = pd.read_csv(a.store / "qa_report.csv")
    if a.clean_list:
        ok = qa[(qa["rows"].fillna(0) > 0) & (qa["pct_days_missing"] <= 10)
                & (qa["split_jumps_unexplained"].astype(object).fillna("") == "")]
        (a.store / "clean_tickers.txt").write_text("\n".join(sorted(ok["ticker"])) + "\n")
        etfs = ["SPY", "QQQ", "IWM", "UPRO", "SPXU", "TQQQ", "SQQQ"]
        print(f"clean list: {len(ok)} of {int((qa['rows'].fillna(0) > 0).sum())} names -> {a.store / 'clean_tickers.txt'}")
        print("ETFs in store / clean:", {t: (t in set(qa["ticker"]), t in set(ok["ticker"])) for t in etfs})
        return 0
    if a.summary:
        return summary(a, qa)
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


def summary(a, qa: pd.DataFrame) -> int:
    """Short enough to paste: distributions, split decisions, years covered, a sampled price check."""
    import json
    ok = qa[qa["rows"].fillna(0) > 0]
    q = lambda c: [round(float(x), 2) for x in ok[c].quantile([.1, .5, .9])] if c in ok else None
    notes = ok["note"].astype(object).fillna("") if "note" in ok else pd.Series(dtype=object)
    s = {
        "tickers": int(len(ok)), "rows_bn": round(float(ok["rows"].sum()) / 1e9, 3),
        "first_year_counts": ok["first_day"].str[:4].value_counts().sort_index().to_dict(),
        "last_year_counts": ok["last_day"].str[:4].value_counts().sort_index().to_dict(),
        "pct_days_missing_p10_p50_p90": q("pct_days_missing"),
        "longest_missing_run_p10_p50_p90": q("longest_missing_run"),
        "rth_bars_per_day_median_p10_p50_p90": q("rth_bars_per_day_median"),
        "thin_days_p10_p50_p90": q("thin_days"),
        "tickers_over_10pct_missing": int((ok["pct_days_missing"] > 10).sum()),
        "splits_applied": int(ok["splits_applied"].astype(object).fillna("").str.count("x").sum()),
        "tickers_with_unexplained_jumps": int((ok["split_jumps_unexplained"].astype(object).fillna("") != "").sum()),
        "notes_already_adjusted": int(notes.str.contains("already adjusted").sum()),
        "notes_left_alone": int(notes.str.contains("left alone").sum()),
        "notes_lookup_failed": int(notes.str.contains("lookup failed").sum()),
        "fixes": {c[4:]: int(ok[c].fillna(0).sum()) for c in ok if c.startswith("fix_")},
        "rows_raw": int(ok["rows_raw"].fillna(0).sum()) if "rows_raw" in ok else None,
    }
    print(json.dumps(s, separators=(",", ":")))
    sample = ok.sample(min(a.sample, len(ok)), random_state=1)["ticker"].tolist()
    stable = []
    for t in sample:
        d = resample(read_bars(a.store, t), "1d")
        if d.empty:
            continue
        y = yf_closes(t, d.index[0].date(), d.index[-1].date())
        if y is None:
            stable.append((t, None))
            continue
        r = (d["close"] / y).dropna()
        if r.empty:
            stable.append((t, None))
            continue
        # piecewise-steady ratio: share of days within 0.5% of the previous day's ratio
        steady = float((abs(r / r.shift(1) - 1) < 0.005).iloc[1:].mean()) if len(r) > 1 else None
        stable.append((t, round(100 * steady, 1) if steady is not None else None))
    print("sample day-to-day ratio steady (% days):", ", ".join(f"{t} {v}" for t, v in stable))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
