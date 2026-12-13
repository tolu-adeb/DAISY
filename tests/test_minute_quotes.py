"""Quote bars: tick cleaning, time-weighted spread, API pagination (mocked), the fetch script, joins."""
from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("pyarrow")

from abg.minute.quotes import QuoteStats, join_bars_quotes, quote_minutes, quotes_path, read_quotes

NY = "America/New_York"


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "fetch_quotes", Path(__file__).resolve().parents[1] / "scripts" / "fetch_quotes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ts(s):
    return pd.Timestamp(s, tz=NY).tz_convert("UTC").isoformat().replace("+00:00", "Z")


def test_time_weighted_spread_and_carry_forward():
    ticks = pd.DataFrame([
        {"t": _ts("2024-03-05 10:00:00"), "bp": 100.00, "ap": 100.01, "bs": 300, "as": 200},
        {"t": _ts("2024-03-05 10:00:30"), "bp": 100.00, "ap": 100.03, "bs": 100, "as": 500},
        {"t": _ts("2024-03-05 10:02:00"), "bp": 100.01, "ap": 100.02, "bs": 100, "as": 100},
    ])
    q = quote_minutes(ticks).set_index("ts")
    m0 = q.loc[pd.Timestamp("2024-03-05 10:00", tz=NY).tz_convert("UTC")]
    assert m0["spread_twa"] == pytest.approx(0.02, abs=1e-9)          # 30s at 1c + 30s at 3c
    assert m0["ask"] == 100.03 and m0["ask_size"] == 500 and m0["n_quotes"] == 2 and m0["session"] == 1
    m1 = q.loc[pd.Timestamp("2024-03-05 10:01", tz=NY).tz_convert("UTC")]
    assert m1["n_quotes"] == 0 and m1["spread"] == pytest.approx(0.03)  # carried forward, no update
    assert m1["spread_bps_twa"] == pytest.approx(0.03 / 100.015 * 1e4, rel=1e-6)


def test_cleaning_counts():
    ticks = pd.DataFrame([
        {"t": _ts("2024-03-05 10:00:00"), "bp": 100.00, "ap": 100.01},
        {"t": _ts("2024-03-05 10:00:01"), "bp": 0.0, "ap": 100.01},       # no bid
        {"t": _ts("2024-03-05 10:00:02"), "bp": 100.05, "ap": 100.01},    # crossed
        {"t": _ts("2024-03-05 10:00:03"), "bp": 1.0, "ap": 200.0},        # stub quote
        {"t": _ts("2024-03-05 10:00:04"), "bp": 100.0, "ap": 100.0},      # locked: kept
        {"t": _ts("2024-03-09 10:00:00"), "bp": 100.0, "ap": 100.01},     # Saturday
        {"t": _ts("2024-03-05 21:00:00"), "bp": 100.0, "ap": 100.01},     # after 20:00
    ])
    st = QuoteStats()
    q = quote_minutes(ticks, st)
    assert dict(st.reasons) == {"no_bid_or_ask": 1, "crossed": 1, "spread_too_wide": 1, "closed_day": 1,
                                "outside_hours": 1}
    assert st.ticks_used == 2 and len(q) == 1 and q["spread"].iloc[0] == 0.0


def test_no_carry_across_days():
    ticks = pd.DataFrame([
        {"sip_timestamp": int(pd.Timestamp("2024-03-05 15:59", tz=NY).value), "bid_price": 10, "ask_price": 10.01},
        {"sip_timestamp": int(pd.Timestamp("2024-03-06 09:31", tz=NY).value), "bid_price": 11, "ask_price": 11.02},
    ])
    q = quote_minutes(ticks)
    assert len(q) == 2                                                   # no bars invented overnight


class FakeSession:
    def __init__(self, pages):
        self.pages, self.calls = list(pages), []

    def get(self, url, timeout=None, params=None, headers=None):
        self.calls.append((url, dict(params or {}), headers))
        body = self.pages.pop(0)
        return SimpleNamespace(status_code=200, json=lambda: body, raise_for_status=lambda: None, text="")


def test_alpaca_and_massive_pagination():
    mod = _load_script()
    lim = mod.RateLimiter(0)
    s = SimpleNamespace(alpaca_key_id="k", alpaca_secret_key="x", polygon_api_key="p", polygon_base_url="https://api.polygon.io")
    sess = FakeSession([{"quotes": [{"t": "a"}], "next_page_token": "T2"}, {"quotes": [{"t": "b"}], "next_page_token": None}])
    df = mod.fetch_alpaca(sess, lim, "BRK-B", date(2024, 3, 5), s)
    assert list(df["t"]) == ["a", "b"]
    assert "/stocks/BRK.B/quotes" in sess.calls[0][0] and sess.calls[1][1]["page_token"] == "T2"
    assert sess.calls[0][1]["feed"] == "sip" and sess.calls[0][2]["APCA-API-KEY-ID"] == "k"
    sess = FakeSession([{"results": [{"sip_timestamp": 1, "bid_price": 1, "ask_price": 2, "bid_size": 1, "ask_size": 1, "x": 0}],
                         "next_url": "https://api.polygon.io/v3/quotes/AAPL?cursor=abc"},
                        {"results": [{"sip_timestamp": 2, "bid_price": 1, "ask_price": 2, "bid_size": 1, "ask_size": 1}]}])
    df = mod.fetch_massive(sess, lim, "AAPL", date(2024, 3, 5), s)
    assert len(df) == 2 and "x" not in df
    assert sess.calls[1][0].endswith("cursor=abc") and not sess.calls[1][1]
    assert all("apiKey" not in c[0] + str(c[1]) for c in sess.calls)
    assert sess.calls[0][2] == {"Authorization": "Bearer p"}


def test_pick_days():
    mod = _load_script()
    days = mod.pick_days(date(2024, 1, 1), date(2024, 3, 31), 3)
    assert len(days) == 9 and days[0] == date(2024, 1, 2) and days[2] == date(2024, 1, 31)
    assert len(mod.pick_days(date(2024, 1, 1), date(2024, 1, 31), 0)) == 21


def test_script_end_to_end(tmp_path):
    mod = _load_script()
    calls = []

    def fake(session, limiter, ticker, day, s):
        calls.append((ticker, day))
        base = 50.0 if ticker == "AAA" else 200.0
        idx = pd.date_range(f"{day} 09:30", f"{day} 15:59:30", freq="30s", tz=NY)
        sp = 0.01 if ticker == "AAA" else 0.05
        return pd.DataFrame({"t": idx.tz_convert("UTC").map(lambda x: x.isoformat()), "bp": base, "ap": base + sp,
                             "bs": 100, "as": 100})
    settings = SimpleNamespace(alpaca_key_id="k", alpaca_secret_key="x")
    argv = ["--source", "alpaca", "--tickers", "AAA,BBB", "--no-etfs", "--start", "2024-01-01",
            "--end", "2024-02-29", "--days-per-month", "2", "--out", str(tmp_path), "--rate", "0"]
    assert mod.main(argv, fetchers={"alpaca": fake}, settings=settings) == 0
    assert len(calls) == 8                                               # 2 tickers x 2 months x 2 days
    assert mod.main(argv, fetchers={"alpaca": fake}, settings=settings) == 0
    assert len(calls) == 8                                               # resumed: nothing refetched
    qa = pd.read_csv(tmp_path / "quotes_qa.csv").set_index("ticker")
    assert qa.loc["AAA", "rth_spread_bps_median"] == pytest.approx(0.01 / 50.005 * 1e4, rel=1e-3)
    assert qa.loc["BBB", "days_with_quotes"] == 4
    q = read_quotes(tmp_path, "AAA", "2024-01-02", "2024-01-02")
    assert len(q) == 390 and str(q.index.tz) == NY
    bars = pd.DataFrame({"close": np.linspace(50, 51, 390)}, index=q.index)
    j = join_bars_quotes(bars, q)
    assert j["spread"].notna().all() and len(j) == 390
    assert quotes_path(tmp_path, "AAA").exists()
    assert mod.main(["--finalize-only", "--out", str(tmp_path)]) == 0


def test_edges_hours_fetch_two_windows_and_keep_only_them(tmp_path):
    mod = _load_script()
    seen = []

    def fake(session, limiter, ticker, day, s):
        seen.append([(a.strftime("%H:%M"), b.strftime("%H:%M")) for a, b in mod._windows(day)])
        idx = pd.date_range(f"{day} 09:30", f"{day} 09:59", freq="1min", tz=NY).append(
            pd.date_range(f"{day} 15:30", f"{day} 15:59", freq="1min", tz=NY))
        return pd.DataFrame({"t": idx.tz_convert("UTC").map(lambda x: x.isoformat()), "bp": 50.0, "ap": 50.01,
                             "bs": 100, "as": 100})
    settings = SimpleNamespace(alpaca_key_id="k", alpaca_secret_key="x")
    argv = ["--source", "alpaca", "--tickers", "AAA", "--no-etfs", "--start", "2024-01-02", "--end", "2024-01-02",
            "--hours", "edges", "--out", str(tmp_path), "--rate", "0"]
    assert mod.main(argv, fetchers={"alpaca": fake}, settings=settings) == 0
    assert seen == [[("09:30", "10:00"), ("15:30", "16:00")]]
    q = read_quotes(tmp_path, "AAA", "2024-01-02", "2024-01-02")
    assert len(q) == 60                                                  # no invented 10:00-15:29 minutes
    with pytest.raises(SystemExit):                                       # one hours mode per store
        mod.main([*argv[:-6], "--hours", "all", "--out", str(tmp_path), "--rate", "0"],
                 fetchers={"alpaca": fake}, settings=settings)


def test_dry_run_leaves_a_plan_for_the_runner_preflight(tmp_path):
    mod = _load_script()
    argv = ["--source", "alpaca", "--tickers", "AAA,BBB", "--no-etfs", "--start", "2024-01-02", "--end", "2024-01-03",
            "--out", str(tmp_path), "--dry-run"]
    assert mod.main(argv) == 0
    assert mod.PLAN == {"calls": 4, "per_minute": 190}
