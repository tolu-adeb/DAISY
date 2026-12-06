"""NBBO quote ticks -> 1-minute quote bars (bid/ask/spread), stored next to the trade bars.

Stored as ``<root>/quotes/<TICKER>.parquet``, one row per minute that had a valid quote in force:

    ts               bar start, UTC
    bid, ask         prevailing NBBO at the end of the minute
    mid, spread      from that closing quote
    spread_twa       time-weighted average spread over the minute (sampled each second)
    spread_bps_twa   time-weighted spread / mid, in basis points - the number to use for cost models
    bid_size, ask_size   sizes on the closing quote (shares)
    n_quotes         quote updates that arrived in the minute (0 = quote carried over unchanged)
    session          0 pre, 1 RTH, 2 post

Cleaning (counted in QuoteStats): non-positive or missing bid/ask, crossed quotes (ask < bid),
spreads wider than ``max_spread_pct`` of mid (stub quotes / bad prints), weekend/holiday stamps and
anything outside 04:00-20:00 ET. Locked quotes (ask == bid) are kept. A quote is carried forward
within a day only, never across the overnight gap.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .calendar import is_trading_day
from .clean import NY, POST, PRE, RTH
from .store import _et_day

QUOTE_COLS = ["ts", "bid", "ask", "mid", "spread", "spread_twa", "spread_bps_twa", "bid_size", "ask_size",
              "n_quotes", "session"]
_ALIASES = {"t": "ts", "timestamp": "ts", "sip_timestamp": "ts", "participant_timestamp": "ts_alt",
            "bp": "bid", "bid_price": "bid", "ap": "ask", "ask_price": "ask",
            "bs": "bid_size", "as": "ask_size"}


@dataclass
class QuoteStats:
    ticks_in: int = 0
    ticks_used: int = 0
    minutes_out: int = 0
    reasons: Counter = field(default_factory=Counter)

    def add(self, k: str, n) -> None:
        if n:
            self.reasons[k] += int(n)

    def merge(self, o: "QuoteStats") -> None:
        self.ticks_in += o.ticks_in
        self.ticks_used += o.ticks_used
        self.minutes_out += o.minutes_out
        self.reasons.update(o.reasons)


def normalize_ticks(raw: pd.DataFrame) -> pd.DataFrame:
    """Alpaca (t/bp/ap/bs/as) or Massive (sip_timestamp/bid_price/...) ticks -> ts,bid,ask,bid_size,ask_size."""
    df = raw.rename(columns={c: _ALIASES.get(str(c), str(c)) for c in raw.columns})
    if "ts" not in df and "ts_alt" in df:
        df = df.rename(columns={"ts_alt": "ts"})
    for c in ("ts", "bid", "ask"):
        if c not in df:
            raise ValueError(f"quote ticks need {c} (got {list(raw.columns)})")
    ts = df["ts"]
    if pd.api.types.is_numeric_dtype(ts):
        mx = float(ts.max()) if len(ts) else 0.0
        ts = pd.to_datetime(ts, unit="ns" if mx > 1e17 else "ms" if mx > 1e11 else "s", utc=True)
    else:
        ts = pd.to_datetime(ts, utc=True, format="ISO8601")
    out = pd.DataFrame({"ts": ts})
    for c in ("bid", "ask", "bid_size", "ask_size"):
        out[c] = pd.to_numeric(df[c], errors="coerce").astype("float64") if c in df else np.nan
    return out


def quote_minutes(raw: pd.DataFrame, stats: QuoteStats | None = None,
                  max_spread_pct: float = 0.10) -> pd.DataFrame:
    """Ticks for one ticker (any number of days) -> cleaned 1-minute quote bars."""
    stats = stats if stats is not None else QuoteStats()
    if raw is None or len(raw) == 0:
        return pd.DataFrame(columns=QUOTE_COLS)
    q = normalize_ticks(raw)
    stats.ticks_in += len(q)
    bad = q["ts"].isna() | ~(q["bid"] > 0) | ~(q["ask"] > 0)
    stats.add("no_bid_or_ask", bad.sum())
    q = q[~bad]
    crossed = q["ask"] < q["bid"]
    stats.add("crossed", crossed.sum())
    q = q[~crossed]
    mid = (q["bid"] + q["ask"]) / 2
    wide = (q["ask"] - q["bid"]) / mid > max_spread_pct
    stats.add("spread_too_wide", wide.sum())
    q = q[~wide]

    et = q["ts"].dt.tz_convert(NY)
    day0 = et.dt.tz_localize(None).dt.normalize()
    ok_days = {d: is_trading_day(d.date()) for d in day0.unique()}
    shut = ~day0.map(ok_days).astype(bool)
    mins = et.dt.hour * 60 + et.dt.minute
    outside = (mins < 240) | (mins >= 1200)
    stats.add("closed_day", shut.sum())
    stats.add("outside_hours", (outside & ~shut).sum())
    keep = ~(shut | outside)
    q, et = q[keep], et[keep]
    stats.ticks_used += len(q)
    if q.empty:
        return pd.DataFrame(columns=QUOTE_COLS)

    q = q.assign(et=et).sort_values("et", kind="stable")
    frames = []
    for _, g in q.groupby(q["et"].dt.normalize(), sort=True):
        frames.append(_one_day(g))
    out = pd.concat(frames, ignore_index=True)
    stats.minutes_out += len(out)
    return out[QUOTE_COLS]


def _one_day(g: pd.DataFrame) -> pd.DataFrame:
    g = g.set_index("et")
    n = g["bid"].resample("1min").count()
    # prevailing quote at each second (last update in the second), carried forward within the day
    sec = g[["bid", "ask", "bid_size", "ask_size"]].resample("1s").last().ffill()
    sec = sec.dropna(subset=["bid", "ask"])
    sec["spread"] = sec["ask"] - sec["bid"]
    sec["bps"] = sec["spread"] / ((sec["ask"] + sec["bid"]) / 2) * 1e4
    m = sec.resample("1min").agg({"bid": "last", "ask": "last", "bid_size": "last", "ask_size": "last",
                                  "spread": "mean", "bps": "mean"}).dropna(subset=["bid", "ask"])
    m = m.rename(columns={"spread": "spread_twa", "bps": "spread_bps_twa"})
    m["mid"] = (m["bid"] + m["ask"]) / 2
    m["spread"] = m["ask"] - m["bid"]
    m["n_quotes"] = n.reindex(m.index).fillna(0).astype("int32")
    mins = m.index.hour * 60 + m.index.minute
    m["session"] = np.where(mins < 570, PRE, np.where(mins < 960, RTH, POST)).astype("int8")
    m.index = m.index.tz_convert("UTC")
    return m.reset_index(names="ts")


# --------------------------------------------------------------------------- store
def quotes_path(root: Path, ticker: str) -> Path:
    return Path(root) / "quotes" / f"{ticker.upper().replace('.', '-')}.parquet"


def day_stage_path(root: Path, ticker: str, day) -> Path:
    return Path(root) / "_qstaging" / ticker.upper() / f"{day}.parquet"


def stage_day(root: Path, ticker: str, day, bars: pd.DataFrame) -> None:
    p = day_stage_path(root, ticker, day)
    p.parent.mkdir(parents=True, exist_ok=True)
    (bars if len(bars) else pd.DataFrame({c: pd.Series(dtype="float64") for c in QUOTE_COLS})).to_parquet(p, index=False)


def finalize_quotes(root: Path, ticker: str) -> dict:
    """Combine a ticker's staged days into quotes/<TICKER>.parquet and return a QA row."""
    files = sorted((Path(root) / "_qstaging" / ticker.upper()).glob("*.parquet"))
    parts = [f for f in (pd.read_parquet(p) for p in files) if len(f)]
    if not parts:
        return {"ticker": ticker, "quote_minutes": 0, "days_requested": len(files), "days_with_quotes": 0}
    df = pd.concat(parts, ignore_index=True)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df.sort_values("ts").drop_duplicates("ts", keep="last")[QUOTE_COLS]
    out = quotes_path(root, ticker)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False, compression="zstd")
    rth = df[df["session"] == RTH]
    return {"ticker": ticker, "quote_minutes": len(df), "days_requested": len(files), "days_with_quotes": len(parts),
            "first_day": str(df["ts"].iloc[0].tz_convert(NY).date()), "last_day": str(df["ts"].iloc[-1].tz_convert(NY).date()),
            "rth_spread_bps_median": round(float(rth["spread_bps_twa"].median()), 3) if len(rth) else None,
            "rth_spread_bps_p90": round(float(rth["spread_bps_twa"].quantile(0.9)), 3) if len(rth) else None,
            "pct_rth_minutes_no_update": round(100 * float((rth["n_quotes"] == 0).mean()), 2) if len(rth) else None}


def read_quotes(root: Path, ticker: str, start=None, end=None, rth_only: bool = True) -> pd.DataFrame:
    """Stored quote bars indexed by tz-aware ET bar start."""
    p = quotes_path(root, ticker)
    if not p.exists():
        raise FileNotFoundError(p)
    filters = []
    if start is not None:
        filters.append(("ts", ">=", _et_day(start).tz_convert("UTC")))
    if end is not None:
        filters.append(("ts", "<", (_et_day(end) + pd.Timedelta(days=1)).tz_convert("UTC")))
    if rth_only:
        filters.append(("session", "==", RTH))
    df = pd.read_parquet(p, filters=filters or None)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df.set_index(df["ts"].dt.tz_convert(NY)).drop(columns="ts").sort_index()


def join_bars_quotes(bars: pd.DataFrame, quotes: pd.DataFrame) -> pd.DataFrame:
    """Trade bars (read_bars) + quote bars (read_quotes) on the same ET minute index.
    Minutes with trades but no stored quote get NaN quote columns (sampled days, pre-2003 etc.)."""
    qcols = ["bid", "ask", "mid", "spread", "spread_twa", "spread_bps_twa", "bid_size", "ask_size", "n_quotes"]
    return bars.join(quotes[qcols], how="left")
