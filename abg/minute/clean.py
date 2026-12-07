"""Cleaning for raw 1-minute OHLCV bars (built for the Rrishab/OHLCV-1m Finnhub dump, works on any
``ticker,timestamp,open,high,low,close,volume`` source).

Two stages, because some checks only make sense on a ticker's whole history:

``clean_month``  - per downloaded file, any number of tickers. Cheap row-level fixes:
    types and column names, bad prices/volume, high/low repair, off-minute stamps, weekend and holiday
    bars, bars outside 04:00-20:00 ET, duplicates. Adds the ``session`` column (0 pre, 1 RTH, 2 post).

``clean_ticker`` - per ticker, full history. Cross-file duplicates, bad prints (one-bar spikes that
    revert, absurd wicks), split detection and adjustment.

Every dropped or changed row is counted by reason in ``CleanStats`` so the QA report can show exactly
what the cleaner did - nothing is fixed silently.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from .calendar import is_trading_day, trading_days

NY = "America/New_York"
PRICE = ["open", "high", "low", "close"]
COLS = ["ticker", "ts", *PRICE, "volume", "session"]
PRE, RTH, POST = 0, 1, 2

_ALIASES = {
    "symbol": "ticker", "sym": "ticker",
    "timestamp": "ts", "time": "ts", "datetime": "ts", "date": "ts", "t": "ts", "window_start": "ts",
    "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume", "vol": "volume",
}

# old:new price ratios a split leaves behind (2.0 = 2-for-1; 0.1 = 1-for-10 reverse)
SPLIT_FACTORS = [2, 3, 4, 5, 1.5, 4 / 3, 5 / 4, 7, 8, 10, 20, 1 / 2, 1 / 3, 1 / 4, 1 / 5, 2 / 3,
                 1 / 8, 1 / 10, 1 / 15, 1 / 20, 1 / 25, 1 / 30, 1 / 50]


@dataclass
class CleanStats:
    rows_in: int = 0
    rows_out: int = 0
    reasons: Counter = field(default_factory=Counter)

    def add(self, reason: str, n: int) -> None:
        if n:
            self.reasons[reason] += int(n)

    def merge(self, other: "CleanStats") -> None:
        self.rows_in += other.rows_in
        self.rows_out += other.rows_out
        self.reasons.update(other.reasons)


@dataclass
class CleanConfig:
    spike_min_pct: float = 0.08      # a one-bar close spike must move at least this much...
    spike_k: float = 25.0            # ...and this many times the ticker's typical 1-min move
    wick_min_pct: float = 0.05       # a wick beyond the body must be at least this much...
    wick_k: float = 20.0             # ...and this many times the typical bar range to be clipped
    split_min_move: float = 0.30     # overnight move needed before a split is even considered
    split_tol: float = 0.04          # how close the move must be to a split ratio


@dataclass
class SplitEvent:
    day: date            # first session at the new price
    factor: float        # old price / new price (2.0 for a 2-for-1)
    confirmed: bool = False
    applied: bool = False


# --------------------------------------------------------------------------- stage 1
def normalize_raw(df: pd.DataFrame) -> pd.DataFrame:
    """Rename columns to ticker/ts/open/high/low/close/volume and make ts a UTC timestamp."""
    df = df.rename(columns={c: _ALIASES.get(str(c).strip().lower(), str(c).strip().lower()) for c in df.columns})
    missing = {"ticker", "ts", "close"} - set(df.columns)
    if missing:
        raise ValueError(f"raw bars are missing {sorted(missing)} (got {list(df.columns)})")
    ts = df["ts"]
    if pd.api.types.is_numeric_dtype(ts):
        mx = float(np.nanmax(ts.to_numpy(dtype="float64"))) if len(ts) else 0.0
        unit = "ns" if mx > 1e17 else "ms" if mx > 1e11 else "s"
        ts = pd.to_datetime(ts, unit=unit, utc=True, errors="coerce")
    else:
        ts = pd.to_datetime(ts, utc=True, errors="coerce")   # tz-naive values are taken as UTC
    out = pd.DataFrame({"ticker": df["ticker"].astype("string").str.strip().str.upper().str.replace(".", "-", regex=False),
                        "ts": ts})
    for c in PRICE + ["volume"]:
        out[c] = pd.to_numeric(df[c], errors="coerce").astype("float64") if c in df.columns else np.nan
    return out


def _session(et: pd.Series) -> np.ndarray:
    mins = et.dt.hour.to_numpy() * 60 + et.dt.minute.to_numpy()
    return np.where(mins < 570, PRE, np.where(mins < 960, RTH, POST)).astype("int8")


def clean_month(raw: pd.DataFrame, stats: CleanStats | None = None) -> pd.DataFrame:
    stats = stats if stats is not None else CleanStats()
    df = normalize_raw(raw)
    stats.rows_in += len(df)

    bad = df["ts"].isna() | df["ticker"].isna() | (df["ticker"] == "")
    stats.add("no_timestamp_or_ticker", bad.sum())
    df = df[~bad]

    # a bar with only a close is usable (open/high/low fall back to it); a bad close is not
    for c in ("open", "high", "low"):
        df[c] = df[c].where(np.isfinite(df[c]) & (df[c] > 0), df["close"])
    bad = ~(np.isfinite(df["close"]) & (df["close"] > 0))
    stats.add("bad_price", bad.sum())
    df = df[~bad]

    neg = df["volume"] < 0
    stats.add("negative_volume", neg.sum())
    df = df[~neg]
    df["volume"] = df["volume"].fillna(0.0)

    hi, lo = df[PRICE].max(axis=1), df[PRICE].min(axis=1)
    stats.add("high_low_repaired", ((df["high"] != hi) | (df["low"] != lo)).sum())
    df["high"], df["low"] = hi, lo

    off = df["ts"] != df["ts"].dt.floor("min")
    stats.add("off_minute_floored", off.sum())
    df["ts"] = df["ts"].dt.floor("min")

    et = df["ts"].dt.tz_convert(NY)
    day0 = et.dt.tz_localize(None).dt.normalize()
    open_days = {d: is_trading_day(d.date()) for d in day0.unique()}
    shut = ~day0.map(open_days).astype(bool)
    stats.add("closed_day", shut.sum())
    df, et = df[~shut], et[~shut]

    mins = et.dt.hour * 60 + et.dt.minute
    outside = (mins < 240) | (mins >= 1200)                     # before 04:00 or from 20:00 ET
    stats.add("outside_hours", outside.sum())
    df, et = df[~outside], et[~outside]

    df = df.assign(session=_session(et))
    n = len(df)
    df = df.sort_values(["ticker", "ts"]).drop_duplicates(["ticker", "ts"], keep="last")
    stats.add("duplicate", n - len(df))
    stats.rows_out += len(df)
    return df[COLS].reset_index(drop=True)


# --------------------------------------------------------------------------- stage 2
def clean_ticker(df: pd.DataFrame, cfg: CleanConfig | None = None,
                 stats: CleanStats | None = None) -> pd.DataFrame:
    """One ticker's full history (output of ``clean_month`` concatenated). Returns cleaned bars."""
    cfg = cfg or CleanConfig()
    stats = stats if stats is not None else CleanStats()
    stats.rows_in += len(df)
    n = len(df)
    df = df.sort_values("ts").drop_duplicates("ts", keep="last").reset_index(drop=True)
    stats.add("duplicate_across_files", n - len(df))
    if len(df) < 3:
        stats.rows_out += len(df)
        return df

    day = df["ts"].dt.tz_convert(NY).dt.date
    c = df["close"].to_numpy()
    same_prev = (day == day.shift(1)).to_numpy()
    same_next = (day == day.shift(-1)).to_numpy()
    lr = np.log(c)
    r_prev = np.abs(lr - np.roll(lr, 1))
    r_next = np.abs(np.roll(lr, -1) - lr)
    r_back = np.abs(np.roll(lr, -1) - np.roll(lr, 1))
    typ = pd.Series(np.where(same_prev, r_prev, np.nan)).rolling(390, min_periods=30).median().bfill().fillna(0.001).to_numpy()
    thr = np.maximum(np.log1p(cfg.spike_min_pct), cfg.spike_k * typ)
    spike = same_prev & same_next & (r_prev > thr) & (r_next > thr) & (r_back < thr / 3)
    stats.add("spike_close_dropped", spike.sum())
    df = df[~spike].reset_index(drop=True)

    body_hi = df[["open", "close"]].max(axis=1)
    body_lo = df[["open", "close"]].min(axis=1)
    rng = ((df["high"] - df["low"]) / df["close"]).rolling(390, min_periods=30).median().bfill().fillna(0.002)
    lim = np.maximum(cfg.wick_min_pct, cfg.wick_k * rng)
    up = (df["high"] - body_hi) / df["close"] > lim
    dn = (body_lo - df["low"]) / df["close"] > lim
    stats.add("wick_clipped", int(up.sum() + dn.sum()))
    df.loc[up, "high"] = body_hi[up]
    df.loc[dn, "low"] = body_lo[dn]

    stats.rows_out += len(df)
    return df


def daily_open_close(df: pd.DataFrame) -> pd.DataFrame:
    """Per ET day: first open, last close and close of the regular session (pre/post-market prints are
    thin and often wild, so they are used only for a ticker with no regular-hours bars at all)."""
    if "session" in df and (df["session"] == RTH).any():
        df = df[df["session"] == RTH]
    et = df["ts"].dt.tz_convert(NY)
    g = df.assign(day=et.dt.date).groupby("day", sort=True)
    return pd.DataFrame({"first_open": g["open"].first(), "last_close": g["close"].last()})


def detect_splits(df: pd.DataFrame, cfg: CleanConfig | None = None) -> list[SplitEvent]:
    """Overnight jumps that sit on a split ratio and stay there: last regular-hours close of day D vs
    the next day's first open (within split_tol of a ratio) AND its close (within 15%, so a one-bar
    bad print at the open is not taken for a split)."""
    cfg = cfg or CleanConfig()
    if df.empty:
        return []
    daily = daily_open_close(df)
    prev = daily["last_close"].shift(1)
    ratio = prev / daily["first_open"]                                   # old / new
    ratio_close = prev / daily["last_close"]
    out = []
    for d, r in ratio.dropna().items():
        if abs(np.log(r)) < np.log1p(cfg.split_min_move):
            continue
        f = min(SPLIT_FACTORS, key=lambda s: abs(np.log(r / s)))
        if abs(r / f - 1) <= cfg.split_tol and abs(np.log(ratio_close[d] / f)) <= np.log1p(0.15):
            out.append(SplitEvent(day=d, factor=float(f)))
    return out


def confirm_splits(found: list[SplitEvent], known: list[tuple[date, float]], days: int = 5,
                   tol: float = 0.05) -> list[SplitEvent]:
    """Mark detected jumps that match a real split (date within ``days``, factor within ``tol``)."""
    for ev in found:
        for kd, kf in known:
            if abs((ev.day - kd).days) <= days and kf > 0 and abs(ev.factor / kf - 1) <= tol:
                ev.confirmed = True
                break
    return found


def apply_splits(df: pd.DataFrame, events: list[SplitEvent]) -> pd.DataFrame:
    """Back-adjust: divide prices before each split by its factor, multiply volume by it."""
    if not events:
        return df
    df = df.copy()
    day = df["ts"].dt.tz_convert(NY).dt.date
    mult = np.ones(len(df))
    for ev in events:
        mult[(day < ev.day).to_numpy()] *= ev.factor
        ev.applied = True
    for col in PRICE:
        df[col] = df[col] / mult
    df["volume"] = df["volume"] * mult
    return df


# --------------------------------------------------------------------------- QA
def coverage(df: pd.DataFrame) -> dict:
    """Day-level coverage for one ticker: what is there, what should be there, what looks thin."""
    if df.empty:
        return {"rows": 0}
    et = df["ts"].dt.tz_convert(NY)
    days = et.dt.date
    rth = df["session"] == RTH
    per_day = days[rth].value_counts()
    first, last = days.iloc[0], days.iloc[-1]
    expected = trading_days(first, last)
    present = set(days.unique())
    missing = [d for d in expected if d not in present]
    med = float(per_day.median()) if len(per_day) else 0.0
    thin = int((per_day < 0.5 * med).sum()) if med else 0
    longest_gap = _longest_run(expected, present)
    return {
        "rows": len(df), "first_day": str(first), "last_day": str(last),
        "days_present": len(present), "days_expected": len(expected), "days_missing": len(missing),
        "pct_days_missing": round(100 * len(missing) / max(len(expected), 1), 2),
        "longest_missing_run": longest_gap,
        "rth_bars_per_day_median": med, "thin_days": thin,
        "pct_rth_bars": round(100 * float(rth.mean()), 2),
        "pct_zero_volume": round(100 * float((df["volume"] <= 0).mean()), 2),
        "min_price": float(df["low"].min()), "max_price": float(df["high"].max()),
    }


def _longest_run(expected: list[date], present: set[date]) -> int:
    best = cur = 0
    for d in expected:
        cur = 0 if d in present else cur + 1
        best = max(best, cur)
    return best
