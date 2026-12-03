"""Daily equity/ETF data loading.

Expected layout: one CSV per ticker in data_dir, named <TICKER>.csv, with columns
date, open, high, low, close, volume (prices split- and dividend-adjusted).
Optional files:
  membership.csv  ticker,start,end   point-in-time universe (end blank = still a member)
  sectors.csv     ticker,sector
  sentiment.csv   date,ticker,score  daily news score in [-1, 1] known before the next open
"""
from __future__ import annotations

import glob
import os
import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Panel:
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    eligible: pd.DataFrame          # bool, point-in-time membership
    sectors: dict
    sentiment: pd.DataFrame | None  # date x ticker

    @property
    def dates(self) -> pd.DatetimeIndex:
        return self.close.index

    @property
    def tickers(self) -> list[str]:
        return list(self.close.columns)


def _read_one(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
    df = df.drop_duplicates("date").set_index("date").sort_index()
    need = ["open", "high", "low", "close", "volume"]
    missing = [c for c in need if c not in df.columns]
    if missing:
        raise ValueError(f"{path}: missing columns {missing}")
    return df[need].astype(float)


def load_panel(data_dir: str, benchmark: str, membership_file: str | None = None,
               sector_file: str | None = None, sentiment_file: str | None = None,
               tickers: list[str] | None = None) -> Panel:
    files = sorted(glob.glob(os.path.join(data_dir, "*.csv")))
    skip = {"membership", "sectors", "sentiment"}
    frames = {}
    for p in files:
        t = os.path.splitext(os.path.basename(p))[0]
        if t.lower() in skip:
            continue
        if tickers is not None and t not in tickers and t != benchmark:
            continue
        frames[t] = _read_one(p)
    if benchmark not in frames:
        raise FileNotFoundError(f"benchmark {benchmark}.csv not found in {data_dir}")
    cal = frames[benchmark].index
    fields = {}
    for f in ["open", "high", "low", "close", "volume"]:
        fields[f] = pd.DataFrame({t: df[f].reindex(cal) for t, df in frames.items()}, index=cal)
    close = fields["close"]

    if membership_file and os.path.exists(membership_file):
        m = pd.read_csv(membership_file)
        elig = pd.DataFrame(False, index=cal, columns=close.columns)
        for _, row in m.iterrows():
            t = row["ticker"]
            if t not in elig.columns:
                continue
            start = pd.to_datetime(row["start"])
            end = pd.to_datetime(row["end"]) if isinstance(row.get("end"), str) and row["end"] else cal[-1]
            elig.loc[(cal >= start) & (cal <= end), t] = True
    else:
        warnings.warn("No membership file: every ticker with data is eligible on every date. "
                      "If the ticker list is today's index members, results carry survivorship bias.")
        elig = close.notna()
    elig = elig & close.notna()

    sectors = {}
    if sector_file and os.path.exists(sector_file):
        s = pd.read_csv(sector_file)
        sectors = dict(zip(s["ticker"], s["sector"]))

    sent = None
    if sentiment_file and os.path.exists(sentiment_file):
        s = pd.read_csv(sentiment_file, parse_dates=["date"])
        sent = s.pivot_table(index="date", columns="ticker", values="score", aggfunc="mean").reindex(cal)

    return Panel(fields["open"], fields["high"], fields["low"], close, fields["volume"], elig, sectors, sent)


def _is_session(d) -> bool:
    try:
        from abg.live.market_hours import is_trading_day
        return bool(is_trading_day(d))
    except Exception:                       # no exchange calendar available: weekdays only
        return d.weekday() < 5


def last_trading_day_of_month(dates: pd.DatetimeIndex) -> np.ndarray:
    """True on the last session of each calendar month.

    Every row but the last is decided by the next row. The last row has no next row, so it is decided by
    the exchange calendar: it is a month end only if no session is left in its month. (Comparing it with a
    missing next row used to flag the last row of every panel, so the live pass, whose last row is
    today, ran the monthly books every day.)"""
    s = pd.Series(dates, index=dates)
    if s.empty:
        return np.zeros(0, dtype=bool)
    month = s.dt.to_period("M")
    out = (month != month.shift(-1)).to_numpy().copy()
    last = pd.Timestamp(dates[-1]).date()
    d, left = last, False
    while True:
        d = d + pd.Timedelta(days=1).to_pytimedelta()
        if d.month != last.month:
            break
        if _is_session(d):
            left = True
            break
    out[-1] = not left
    return out


def last_trading_day_of_week(dates: pd.DatetimeIndex) -> np.ndarray:
    """True on the last session of each calendar week. The last row has no next row to compare with, so it counts
    only if it is a Friday (a week that ends early for a holiday is missed there; research clocks only)."""
    if len(dates) == 0:
        return np.zeros(0, dtype=bool)
    wk = np.asarray(dates.to_period("W-FRI"))
    out = np.append(wk[:-1] != wk[1:], dates[-1].dayofweek == 4)
    return out.astype(bool)
