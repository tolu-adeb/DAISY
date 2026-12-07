"""On-disk minute store: ``<root>/bars/<TICKER>.parquet`` plus ``<root>/qa_report.csv``.

Build flow (see scripts/fetch_ohlcv1m.py):
    raw file -> clean_month -> stage_frame  (<root>/_staging/<TICKER>/<label>.parquet)
    all files staged -> finalize_ticker per ticker -> bars/<TICKER>.parquet + one QA row

The staging copy (row-cleaned, never split-adjusted) is kept by default and is the source of truth:
bars/ is always rebuilt from it, so a later run that adds more months re-finalizes a ticker from all
of its staged months and can never double-adjust a split.

Stored schema: ts (timestamp, UTC), open, high, low, close, volume (float64), session (int8: 0 pre,
1 RTH, 2 post). Rows sorted by ts, zstd-compressed. Prices are whatever the source gave, back-adjusted
for splits only where the build confirmed one (see the QA ``splits_applied`` column); never
dividend-adjusted.
"""
from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from .clean import (NY, RTH, CleanConfig, CleanStats, SplitEvent, apply_splits, clean_ticker, daily_open_close,
                    confirm_splits, coverage, detect_splits)

STORE_COLS = ["ts", "open", "high", "low", "close", "volume", "session"]


def bars_path(root: Path, ticker: str) -> Path:
    return Path(root) / "bars" / f"{ticker.upper().replace('.', '-')}.parquet"


# --------------------------------------------------------------------------- build
def stage_frame(df: pd.DataFrame, root: Path, label: str) -> int:
    """Write each ticker's rows of a cleaned frame to the staging area. Returns tickers written."""
    stage = Path(root) / "_staging"
    n = 0
    for t, g in df.groupby("ticker", sort=False):
        d = stage / str(t)
        d.mkdir(parents=True, exist_ok=True)
        g.drop(columns="ticker").to_parquet(d / f"{label}.parquet", index=False, compression="zstd")
        n += 1
    return n


def staged_tickers(root: Path) -> list[str]:
    stage = Path(root) / "_staging"
    return sorted(p.name for p in stage.iterdir() if p.is_dir()) if stage.is_dir() else []


SplitLookup = Callable[[str], list[tuple[date, float]]]


def match_known_splits(df: pd.DataFrame, found: list[SplitEvent], known: list[tuple[date, float]],
                       tol: float = 0.25) -> tuple[list[SplitEvent], str]:
    """Known splits drive the adjustment; detection only flags what is left over.

    For each known split inside the data, look at the overnight ratio (last close before / first open
    on the split day). Within ``tol`` (log distance) of the factor -> the source is unadjusted there:
    adjust by the exact known factor, even when the price also moved a lot that morning (TSLA rose 12%
    on its 2020-08-31 5:1 split day, which a plain ratio match misses). Near 1 -> the source is
    already adjusted for that split: leave it. Anything else -> note it, leave it.
    """
    if df.empty:
        return found, ""
    daily = daily_open_close(df)
    days = list(daily.index)
    notes = []
    for kd, kf in known:
        if not kf or kf <= 0 or not days or kd <= days[0] or kd > days[-1]:
            continue
        j = next(i for i, d in enumerate(days) if d >= kd)
        if (days[j] - kd).days > 5:
            notes.append(f"{kd}x{kf:g} no data near it")
            continue
        r = daily["last_close"].iat[j - 1] / daily["first_open"].iat[j]
        if abs(np.log(r / kf)) <= np.log1p(tol):
            found = [e for e in found if abs((e.day - days[j]).days) > 5]
            found.append(SplitEvent(day=days[j], factor=float(kf), confirmed=True))
        elif abs(np.log(r)) <= np.log1p(tol):
            notes.append(f"{kd}x{kf:g} already adjusted (source or earlier build)")
            found = [e for e in found if abs((e.day - days[j]).days) > 5]
        else:
            notes.append(f"{kd}x{kf:g} overnight ratio {r:.2f}: left alone")
    return sorted(found, key=lambda e: e.day), "; ".join(notes)


def finalize_ticker(root: Path, ticker: str, cfg: CleanConfig | None = None, split_mode: str = "report",
                    known_splits: SplitLookup | None = None, keep_staging: bool = True) -> dict:
    """Merge a ticker's staged files, run full-history cleaning, write bars/<TICKER>.parquet.

    split_mode: "off" (skip), "report" (detect, don't touch prices), "confirmed" (adjust only jumps
    that match a split from ``known_splits``), "auto" (adjust every detected jump - risky).
    """
    root = Path(root)
    d = root / "_staging" / ticker
    files = sorted(d.glob("*.parquet"))
    if not files:
        return {"ticker": ticker, "rows": 0, "status": "no data"}
    raw = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    stats = CleanStats()
    df = clean_ticker(raw, cfg, stats)

    found: list[SplitEvent] = [] if split_mode == "off" else detect_splits(df, cfg)
    note = ""
    if split_mode == "confirmed":
        if known_splits is None:
            note = "no split source; nothing adjusted"
        else:
            try:
                found, note = match_known_splits(df, found, known_splits(ticker))
            except Exception as e:  # a lookup failure must not lose the ticker
                note = f"split lookup failed: {e}"
        df = apply_splits(df, [e for e in found if e.confirmed])
    elif split_mode == "auto":
        df = apply_splits(df, found)

    out = bars_path(root, ticker)
    out.parent.mkdir(parents=True, exist_ok=True)
    df = df[STORE_COLS].sort_values("ts").reset_index(drop=True)
    df.to_parquet(out, index=False, compression="zstd")
    if not keep_staging:
        shutil.rmtree(d, ignore_errors=True)

    qa = {"ticker": ticker, "status": "ok", **coverage(df),
          "rows_raw": stats.rows_in, **{f"fix_{k}": v for k, v in sorted(stats.reasons.items())},
          "split_jumps_found": ";".join(f"{e.day}x{e.factor:g}" for e in found),
          "splits_applied": ";".join(f"{e.day}x{e.factor:g}" for e in found if e.applied),
          "split_jumps_unexplained": ";".join(f"{e.day}x{e.factor:g}" for e in found if not e.applied),
          "note": note}
    return qa


def resplit_ticker(root: Path, ticker: str, known_splits: SplitLookup, cfg: CleanConfig | None = None,
                   prior: dict | None = None) -> dict:
    """Re-check splits on a finished bars file (no staging needed) and fix what the build missed.

    Idempotent: a split already applied no longer shows a jump, so it is never applied twice.
    Returns the QA split columns (cumulative with ``prior``, the ticker's existing QA row)."""
    path = bars_path(root, ticker)
    df = pd.read_parquet(path)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    found = detect_splits(df, cfg)
    try:
        found, note = match_known_splits(df, found, known_splits(ticker))
    except Exception as e:  # a lookup failure must not lose the ticker
        note = f"split lookup failed: {e}"
    new = [e for e in found if e.confirmed]
    if new:
        df = apply_splits(df, new)
        tmp = path.with_suffix(".tmp")
        df[STORE_COLS].sort_values("ts").to_parquet(tmp, index=False, compression="zstd")
        tmp.replace(path)
    before = str((prior or {}).get("splits_applied") or "")
    before = "" if before == "nan" else before
    applied = ";".join(x for x in [before, *(f"{e.day}x{e.factor:g}" for e in new)] if x)
    return {"ticker": ticker, "split_jumps_found": ";".join(f"{e.day}x{e.factor:g}" for e in found),
            "splits_applied": applied,
            "split_jumps_unexplained": ";".join(f"{e.day}x{e.factor:g}" for e in found if not e.applied),
            "note": note, "resplit_new": len(new)}


def write_qa(root: Path, rows: list[dict]) -> Path:
    """Merge new QA rows into qa_report.csv (one row per ticker, newest wins)."""
    path = Path(root) / "qa_report.csv"
    if not rows:
        return path
    new = pd.DataFrame(rows)
    if path.exists():
        old = pd.read_csv(path)
        new = pd.concat([old[~old["ticker"].isin(new["ticker"])], new], ignore_index=True)
    new.sort_values("ticker").to_csv(path, index=False)
    return path


def load_state(root: Path) -> dict:
    p = Path(root) / "_state.json"
    return json.loads(p.read_text()) if p.exists() else {"done": []}


def save_state(root: Path, state: dict) -> None:
    p = Path(root) / "_state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=1))


# --------------------------------------------------------------------------- read
_RULES = {"1m": None, "5m": "5min", "15m": "15min", "30m": "30min", "1h": "60min"}


def _et_day(x) -> pd.Timestamp:
    """Midnight ET of a date, string or (naive or tz-aware) timestamp."""
    t = pd.Timestamp(x)
    t = t.tz_localize(NY) if t.tzinfo is None else t.tz_convert(NY)
    return t.normalize()


def stale_tickers(root: Path) -> list[str]:
    """Staged tickers whose bars file is missing or older than their newest staged file
    (e.g. a run that crashed before finalizing names it had already staged)."""
    out = []
    for t in staged_tickers(root):
        files = list((Path(root) / "_staging" / t).glob("*.parquet"))
        if not files:
            continue
        bars = bars_path(root, t)
        if not bars.exists() or bars.stat().st_mtime < max(f.stat().st_mtime for f in files):
            out.append(t)
    return out


def read_bars(root: Path, ticker: str, start=None, end=None, rth_only: bool = True) -> pd.DataFrame:
    """Stored bars as a frame indexed by tz-aware ET timestamps (bar start)."""
    path = bars_path(root, ticker)
    if not path.exists():
        raise FileNotFoundError(path)
    filters = []
    if start is not None:
        filters.append(("ts", ">=", _et_day(start).tz_convert("UTC")))
    if end is not None:
        filters.append(("ts", "<", (_et_day(end) + pd.Timedelta(days=1)).tz_convert("UTC")))
    if rth_only:
        filters.append(("session", "==", RTH))
    df = pd.read_parquet(path, filters=filters or None)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df.set_index(df["ts"].dt.tz_convert(NY)).drop(columns="ts").sort_index()


def resample(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """1-minute ET bars -> 1m/5m/15m/30m/1h (bins start on the half hour) or 1d/1wk/1mo."""
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    cols = list(agg)
    if df.empty or interval == "1m":
        return df[cols]
    if interval in _RULES:
        out = df[cols].resample(_RULES[interval], origin="start_day", offset="30min" if interval == "1h" else None,
                                label="left", closed="left").agg(agg)
        return out.dropna(subset=["close"])
    daily = df[cols].groupby(df.index.tz_localize(None).normalize()).agg(agg)
    daily.index.name = "date"
    if interval == "1d":
        return daily
    rule = {"1wk": "W-FRI", "1mo": "ME"}.get(interval)
    if rule is None:
        raise ValueError(f"unsupported interval {interval!r}")
    return daily.resample(rule).agg(agg).dropna(subset=["close"])
