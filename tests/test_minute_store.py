"""Minute store: calendar, cleaning, split handling, the fetch script (offline) and the provider."""
from __future__ import annotations

import asyncio
from datetime import date

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("pyarrow")

from abg.minute.calendar import is_trading_day, trading_days
from abg.minute.clean import CleanStats, clean_month, clean_ticker, detect_splits
from abg.minute.store import bars_path, read_bars, resample

NY = "America/New_York"


# --------------------------------------------------------------------------- calendar
@pytest.mark.parametrize("year,n", [(2000, 252), (2001, 248), (2004, 252), (2007, 251), (2008, 253),
                                    (2012, 250), (2018, 251), (2020, 253), (2021, 252), (2022, 251),
                                    (2024, 252), (2025, 250)])
def test_trading_day_counts(year, n):
    assert len(trading_days(date(year, 1, 1), date(year, 12, 31))) == n


def test_special_days():
    assert not is_trading_day(date(2001, 9, 12))          # 9/11
    assert not is_trading_day(date(2012, 10, 29))         # Sandy
    assert is_trading_day(date(2021, 12, 31))             # Jan 1 2022 was a Saturday: no observance
    assert not is_trading_day(date(2020, 7, 3))           # July 4 on Saturday -> Friday off
    assert is_trading_day(date(1997, 1, 20))              # MLK not a market holiday before 1998
    assert not is_trading_day(date(2023, 6, 19))          # Juneteenth


# --------------------------------------------------------------------------- fixtures
def _day_bars(ticker: str, d: date, price: float, rng, pre_post: bool = True) -> pd.DataFrame:
    start = "04:00" if pre_post else "09:30"
    end = "19:59" if pre_post else "15:59"
    idx = pd.date_range(f"{d} {start}", f"{d} {end}", freq="1min", tz=NY)
    r = rng.normal(0, 0.0005, len(idx))
    close = price * np.exp(np.cumsum(r))
    open_ = np.r_[price, close[:-1]]
    hi = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.0003, len(idx))))
    lo = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.0003, len(idx))))
    return pd.DataFrame({"timestamp": idx.tz_convert("UTC"), "open": open_, "high": hi, "low": lo,
                         "close": close, "volume": rng.integers(100, 5000, len(idx)).astype(float),
                         "ticker": ticker})


def _month(ticker_prices: dict, days: list[date], rng) -> pd.DataFrame:
    frames = []
    for t, price_fn in ticker_prices.items():
        for d in days:
            frames.append(_day_bars(t, d, price_fn(d), rng, pre_post=(t == "AAPL")))
    return pd.concat(frames, ignore_index=True)


@pytest.fixture
def source(tmp_path):
    """Two HF-style monthly files with dirty rows mixed in."""
    rng = np.random.default_rng(7)
    aug = trading_days(date(2020, 8, 3), date(2020, 8, 31))
    sep = trading_days(date(2020, 9, 1), date(2020, 9, 30))
    aapl = lambda d: 500.0 if d < date(2020, 8, 31) else 125.0          # real 4:1 split, unadjusted
    xyz = lambda d: 40.0 if d < date(2020, 9, 15) else 20.0             # 2x drop with no real split
    spy = lambda d: 340.0
    m1 = _month({"AAPL": aapl, "XYZ": xyz, "SPY": spy}, aug, rng)
    m2 = _month({"AAPL": aapl, "XYZ": xyz, "SPY": spy}, sep, rng)

    def ts(s):
        return pd.Timestamp(s, tz=NY).tz_convert("UTC")
    junk = pd.DataFrame([
        {"timestamp": ts("2020-08-29 10:00"), "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1, "ticker": "SPY"},   # Saturday
        {"timestamp": ts("2020-08-12 21:00"), "open": 340, "high": 340, "low": 340, "close": 340, "volume": 1, "ticker": "SPY"},  # 9pm
        {"timestamp": ts("2020-08-12 11:00:30"), "open": 340, "high": 340, "low": 340, "close": 340, "volume": 1, "ticker": "ZZZ"},  # off-minute
        {"timestamp": ts("2020-08-12 11:01"), "open": 340, "high": 339, "low": 341, "close": 340, "volume": 1, "ticker": "ZZZ"},    # high<low
        {"timestamp": ts("2020-08-12 11:02"), "open": 340, "high": 340, "low": 340, "close": np.nan, "volume": 1, "ticker": "ZZZ"},
        {"timestamp": ts("2020-08-12 11:03"), "open": 340, "high": 340, "low": 340, "close": 0.0, "volume": 1, "ticker": "ZZZ"},
    ])
    m1 = pd.concat([m1, junk, m1.iloc[:50]], ignore_index=True)        # + 50 exact duplicates
    # bad print: one SPY bar's close x10 that reverts; one absurd high wick
    i = m1.index[(m1["ticker"] == "SPY") & (m1["timestamp"] == ts("2020-08-13 11:00"))][0]
    m1.loc[i, ["close", "high"]] = [3400.0, 3400.0]
    j = m1.index[(m1["ticker"] == "SPY") & (m1["timestamp"] == ts("2020-08-14 12:00"))][0]
    m1.loc[j, "high"] = m1.loc[j, "close"] * 1.5
    holiday = _day_bars("SPY", date(2020, 9, 7), 340, rng, pre_post=False)  # Labor Day
    m2 = pd.concat([m2, holiday], ignore_index=True)
    src = tmp_path / "hf" / "data"
    src.mkdir(parents=True)
    m1.sample(frac=1, random_state=1).to_parquet(src / "ohlcv_2020-08.parquet", index=False)
    m2.to_parquet(src / "ohlcv_2020-09.parquet", index=False)
    return src


# --------------------------------------------------------------------------- cleaning units
def test_clean_month_counts_every_fix(source):
    st = CleanStats()
    df = clean_month(pd.read_parquet(source / "ohlcv_2020-08.parquet"), st)
    r = st.reasons
    assert r["closed_day"] == 1 and r["outside_hours"] == 1
    assert r["duplicate"] >= 50 and r["bad_price"] == 2
    assert r["off_minute_floored"] == 1 and r["high_low_repaired"] >= 1
    assert st.rows_in - st.rows_out == sum(v for k, v in r.items() if k not in ("off_minute_floored", "high_low_repaired"))
    assert (df["high"] >= df[["open", "close"]].max(axis=1)).all()
    assert set(df["session"].unique()) == {0, 1, 2}


def test_spike_and_wick(source):
    df = clean_month(pd.read_parquet(source / "ohlcv_2020-08.parquet"))
    spy = df[df["ticker"] == "SPY"].drop(columns="ticker")
    st = CleanStats()
    out = clean_ticker(spy, stats=st)
    assert st.reasons["spike_close_dropped"] == 1
    assert st.reasons["wick_clipped"] >= 1
    assert out["high"].max() < 400


def test_split_detection(source):
    frames = [clean_month(pd.read_parquet(p)) for p in sorted(source.glob("*.parquet"))]
    df = pd.concat(frames)
    aapl = detect_splits(clean_ticker(df[df["ticker"] == "AAPL"].drop(columns="ticker")))
    assert [(e.day, e.factor) for e in aapl] == [(date(2020, 8, 31), 4.0)]
    xyz = detect_splits(clean_ticker(df[df["ticker"] == "XYZ"].drop(columns="ticker")))
    assert [(e.day, e.factor) for e in xyz] == [(date(2020, 9, 15), 2.0)]


# --------------------------------------------------------------------------- end to end
def _run(source, out, extra=()):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("fetch_ohlcv1m",
                                                  Path(__file__).resolve().parents[1] / "scripts" / "fetch_ohlcv1m.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    known = {"AAPL": [(date(2020, 8, 31), 4.0)]}
    mod.yfinance_splits = lambda: (lambda t: known.get(t, []))
    return mod.main(["--source-dir", str(source), "--out", str(out), "--tickers", "AAPL,XYZ,SPY",
                     "--no-etfs", "--min-free-gb", "0", *extra])


def test_script_end_to_end(source, tmp_path):
    out = tmp_path / "store"
    assert _run(source, out) == 0
    qa = pd.read_csv(out / "qa_report.csv").set_index("ticker")
    assert set(qa.index) == {"AAPL", "XYZ", "SPY"}                       # ZZZ filtered out
    assert qa.loc["AAPL", "splits_applied"] == "2020-08-31x4"
    assert qa.loc["XYZ", "split_jumps_unexplained"] == "2020-09-15x2"    # flagged, not touched
    assert qa.loc["SPY", "days_missing"] == 0
    aapl = pd.read_parquet(bars_path(out, "AAPL"))
    assert aapl["close"].between(100, 150).all()                         # back-adjusted
    xyz = pd.read_parquet(bars_path(out, "XYZ"))
    assert xyz["close"].max() > 35                                       # left alone
    # re-running is a no-op for downloads and does not double-adjust
    assert _run(source, out) == 0
    assert pd.read_parquet(bars_path(out, "AAPL"))["close"].between(100, 150).all()
    assert _run(source, out, ["--finalize-only"]) == 0
    assert pd.read_parquet(bars_path(out, "AAPL"))["close"].between(100, 150).all()


def test_read_and_resample(source, tmp_path):
    out = tmp_path / "store"
    _run(source, out)
    rth = read_bars(out, "SPY", date(2020, 8, 3), date(2020, 8, 3))
    assert len(rth) == 390 and str(rth.index.tz) == NY
    assert rth.index[0].strftime("%H:%M") == "09:30"
    h = resample(rth, "1h")
    assert h.index[0].strftime("%H:%M") == "09:30" and len(h) == 7
    assert len(resample(rth, "5m")) == 78
    d = resample(read_bars(out, "SPY", date(2020, 8, 1), date(2020, 8, 31)), "1d")
    assert len(d) == 21
    allday = read_bars(out, "AAPL", date(2020, 8, 3), date(2020, 8, 3), rth_only=False)
    assert len(allday) == 960


def test_provider(source, tmp_path, settings):
    from abg.providers.minute import MinuteStoreProvider
    out = tmp_path / "store"
    _run(source, out)
    p = MinuteStoreProvider(settings, None)
    assert not p.is_configured()
    settings.minute_dir = out
    assert p.is_configured()
    ph = asyncio.run(p.get_history("SPY", date(2020, 8, 3), date(2020, 8, 7), "5m"))
    assert len(ph.df) == 5 * 78 and ph.source == "minute" and ph.df.index.tz is None
    assert ph.df.index[0] == pd.Timestamp("2020-08-03 13:30")          # 09:30 ET in UTC, tz-naive
    ph = asyncio.run(p.get_history("AAPL", date(2020, 8, 1), date(2020, 9, 30), "1d"))
    assert ph.df["close"].between(100, 150).all()
    from abg.errors import NoDataError
    with pytest.raises(NoDataError):
        asyncio.run(p.get_history("NOPE", date(2020, 8, 3), date(2020, 8, 7), "1m"))


# --------------------------------------------------------------------------- review fixes
def test_dotted_class_shares_are_kept(tmp_path):
    """The source may spell class shares BRK.B; the universe says BRK-B. Both must match."""
    rng = np.random.default_rng(3)
    src = tmp_path / "hf" / "data"
    src.mkdir(parents=True)
    days = trading_days(date(2020, 8, 3), date(2020, 8, 7))
    _month({"BRK.B": lambda d: 210.0}, days, rng).to_parquet(src / "ohlcv_2020-08.parquet", index=False)
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("f2", Path(__file__).resolve().parents[1] / "scripts" / "fetch_ohlcv1m.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.yfinance_splits = lambda: (lambda t: [])
    assert mod.main(["--source-dir", str(src), "--out", str(tmp_path / "s2"), "--tickers", "BRK-B", "--no-etfs", "--min-free-gb", "0"]) == 0
    assert bars_path(tmp_path / "s2", "BRK-B").exists()


def test_stale_staged_tickers_are_finalized(source, tmp_path):
    from abg.minute.store import stale_tickers
    out = tmp_path / "store"
    _run(source, out)
    assert stale_tickers(out) == []
    bars_path(out, "XYZ").unlink()                 # as if a run stopped after staging, before finalizing
    assert stale_tickers(out) == ["XYZ"]
    _run(source, out)                              # nothing new to download, XYZ still gets rebuilt
    assert bars_path(out, "XYZ").exists() and stale_tickers(out) == []


def test_growing_universe_warns(source, tmp_path, caplog):
    import logging
    out = tmp_path / "store"
    _run(source, out)
    caplog.set_level(logging.WARNING)
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("f3", Path(__file__).resolve().parents[1] / "scripts" / "fetch_ohlcv1m.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.yfinance_splits = lambda: (lambda t: [])
    mod.main(["--source-dir", str(source), "--out", str(out), "--tickers", "AAPL,XYZ,SPY,ZZZ", "--no-etfs", "--min-free-gb", "0"])
    assert "will NOT be re-read" in caplog.text


def test_read_bars_accepts_tz_aware_bounds(source, tmp_path):
    out = tmp_path / "store"
    _run(source, out)
    a = read_bars(out, "SPY", pd.Timestamp("2020-08-03", tz="UTC"), pd.Timestamp("2020-08-03 12:00", tz=NY))
    b = read_bars(out, "SPY", "2020-08-03", "2020-08-03")
    assert len(a) == len(b) == 390


def test_stops_when_disk_is_low(source, tmp_path):
    out = tmp_path / "store"
    assert _run(source, out, ["--min-free-gb", "1e9"]) == 3          # more than any disk has (last flag wins)
    assert not (out / "bars").exists()
    assert _run(source, out) == 0 and bars_path(out, "SPY").exists()


def test_known_split_with_a_big_gap_is_still_adjusted_and_adjusted_sources_are_left_alone(tmp_path):
    """TSLA 2020-08-31: 5:1 split and +12% that morning (ratio 4.46, not within 4% of 5)."""
    from abg.minute.store import finalize_ticker, stage_frame
    rng = np.random.default_rng(11)
    days = trading_days(date(2020, 8, 24), date(2020, 9, 4))
    gap = _month({"TSLA": lambda d: 2000.0 if d < date(2020, 8, 31) else 400.0 * 1.12,
                  "DONE": lambda d: 100.0}, days, rng)                 # DONE: source already adjusted
    stage_frame(clean_month(gap), tmp_path, "m")
    known = {"TSLA": [(date(2020, 8, 31), 5.0)], "DONE": [(date(2020, 8, 31), 4.0)]}
    qa = finalize_ticker(tmp_path, "TSLA", split_mode="confirmed", known_splits=lambda t: known[t])
    assert qa["splits_applied"] == "2020-08-31x5" and qa["split_jumps_unexplained"] == ""
    t = pd.read_parquet(bars_path(tmp_path, "TSLA"))
    assert t["close"].between(380, 470).all()
    qa = finalize_ticker(tmp_path, "DONE", split_mode="confirmed", known_splits=lambda t: known[t])
    assert qa["splits_applied"] == "" and "already adjusted" in qa["note"]
    assert pd.read_parquet(bars_path(tmp_path, "DONE"))["close"].between(95, 105).all()


def test_rth_only(source, tmp_path):
    out = tmp_path / "store"
    assert _run(source, out, ["--rth-only"]) == 0
    a = read_bars(out, "AAPL", date(2020, 8, 3), date(2020, 8, 3), rth_only=False)
    assert len(a) == 390


def test_resplit_fixes_a_finished_store_once(source, tmp_path):
    out = tmp_path / "store"
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("f4", Path(__file__).resolve().parents[1] / "scripts" / "fetch_ohlcv1m.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.yfinance_splits = lambda: (lambda t: [])                       # the build had no split info
    base = ["--source-dir", str(source), "--out", str(out), "--tickers", "AAPL,XYZ,SPY", "--no-etfs", "--min-free-gb", "0"]
    assert mod.main([*base, "--drop-staging"]) == 0
    assert pd.read_parquet(bars_path(out, "AAPL"))["close"].max() > 400        # unadjusted
    mod.yfinance_splits = lambda: (lambda t: [(date(2020, 8, 31), 4.0)] if t == "AAPL" else [])
    for _ in range(2):                                                       # twice: idempotent
        assert mod.main(["--out", str(out), "--resplit"]) == 0
        assert pd.read_parquet(bars_path(out, "AAPL"))["close"].between(100, 150).all()
    qa = pd.read_csv(out / "qa_report.csv").set_index("ticker")
    assert qa.loc["AAPL", "splits_applied"] == "2020-08-31x4"
    assert qa.loc["XYZ", "split_jumps_unexplained"] == "2020-09-15x2"
    assert qa.loc["SPY", "rth_bars_per_day_median"] == 390                   # coverage columns kept
