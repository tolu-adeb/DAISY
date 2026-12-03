"""The edge search (docs/29): limit-entry fills, the filtered breakout variants, registration and trial counting."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from abg.research_bot import search as SR
from abg.research_bot.costs import CostModel
from abg.research_bot.families.orb_plus import run as orb_plus
from abg.research_bot.paper import Signal, fill, trades_frame
from abg.research_bot.run import synthetic_minute


def _day(rows, start="2025-03-03 09:30"):
    idx = pd.date_range(start, periods=len(rows), freq="5min")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx).assign(volume=1e5)


def test_a_limit_fills_only_when_traded_through_and_pays_only_the_fee_going_in():
    b = _day([(100, 101, 99.5, 100.5), (100.6, 101, 100.2, 100.8), (100.7, 100.9, 99.9, 100.1),
              (100.1, 103, 100, 102.8), (102.8, 103.5, 102.5, 103)])
    s = Signal(b.index[0], "X", "long", 100.5, stop=98.0, target=105.0, session_exit=True, adv_usd=5e9, limit=100.0, limit_bars=4)
    f = fill(s, b, CostModel())
    assert f["status"] in ("open", "closed") and f["entry"] == "limit"     # the toy day ends before the close
    assert f["realistic"]["entry_ts"] == b.index[2].isoformat()            # bar 2 trades through 100 (low 99.9)
    assert f["realistic"]["entry"] == pytest.approx(100.0 * (1 + 0.5 / 1e4))  # fee allowance only
    assert f["ideal"]["entry"] == 100.0 and f["risk"] == pytest.approx(2.0)


def test_a_touch_is_an_ideal_fill_but_a_missed_real_trade():
    b = _day([(100, 101, 99.5, 100.5), (100.6, 101, 100.0, 100.8), (100.8, 102, 100.5, 101.5), (101.5, 102, 101, 101.8)],
             start="2025-03-03 15:40")                                       # the last bar is the session's last
    s = Signal(b.index[0], "X", "long", 100.5, stop=98.0, session_exit=True, adv_usd=5e9, limit=100.0, limit_bars=3)
    f = fill(s, b, CostModel())
    assert f["ideal"] and f["realistic"] is None
    assert len(trades_frame([f], "ideal")) == 1 and len(trades_frame([f], "realistic")) == 0
    never = fill(Signal(b.index[0], "X", "long", 100.5, stop=98.0, session_exit=True, limit=90.0, limit_bars=3), b)
    assert never["status"] == "no fill"


def test_filters_only_remove_signals_and_retest_rests_at_the_range_high():
    bars = synthetic_minute(n_days=80, syms=3, seed=4)
    bars["SPY"] = bars.pop("SYN3")
    base = orb_plus(bars, {"entry": "market"})
    keys = {(s.symbol, s.ts.date()) for s in base}            # a filter can move a day's entry later, never add a day
    for p in ({"gap_min": 0.005}, {"rvol_min": 1.2}, {"spy_agree": True}):
        sub = orb_plus(bars, {"entry": "market", **p})
        assert {(s.symbol, s.ts.date()) for s in sub} <= keys and len(sub) <= len(base)
    rt = orb_plus(bars, {"entry": "retest"})
    assert rt and all(s.limit == pytest.approx(s.meta["or_high"]) for s in rt)
    assert orb_plus({k: v for k, v in bars.items() if k != "SPY"}, {"spy_agree": True}) == []


def test_search_is_registered_counts_every_trial_and_guards_the_holdout(tmp_path, monkeypatch):
    h = SR.spec_hash(1)
    assert h == SR.spec_hash(1) and len(h) == 16
    doc = tmp_path / "29.md"
    assert SR.registered(1, doc) is None
    doc.write_text(f"Batch 1 fingerprint: `{h}`\n")
    assert SR.registered(1, doc) == h
    bars = synthetic_minute(n_days=150, syms=3, seed=5, start="2024-06-03")
    bars["SPY"] = bars.pop("SYN3")
    with pytest.raises(ValueError, match="not registered"):
        monkeypatch.setattr(SR, "DOC", tmp_path / "missing.md")
        SR.run_batch(1, bars, tmp_path)
    monkeypatch.setattr(SR, "DOC", doc)
    out = SR.run_batch(1, bars, tmp_path, draws=5, shuffles=2)
    n_var = len(SR.BATCHES[1]["variants"])
    assert len(out["rows"]) == n_var and out["trials_total"] == n_var * len(SR.BATCHES[1]["grid_targets"])
    assert out["rows"][-1]["trials_counted"] == out["trials_total"]          # the last variant corrects for all of them
    with pytest.raises(ValueError, match="already ran"):
        SR.run_batch(1, bars, tmp_path)
    fails = [r["variant"] for r in out["rows"] if r["passed"] != r["of"]]
    if fails:
        with pytest.raises(ValueError, match="no holdout run"):
            SR.holdout(fails[0], bars, tmp_path)


def test_batch_2_reads_only_what_batch_1_never_saw(tmp_path, monkeypatch):
    assert SR.spec_hash(1) == "6d07581c7bd76f28"                              # adding a batch never moves an old fingerprint
    b2 = SR.BATCHES[2]
    assert not set(b2["symbols"]) & set(b2["seen"]["symbols"]) and len(set(b2["symbols"])) == 60
    assert SR.window_for(2, "ABBV") == ("2016-01-04", SR.HOLDOUT_FROM)        # a new name: the whole search window
    assert SR.window_for(2, "AAPL") == ("2016-01-04", "2020-01-01")          # an old name: only the years batch 1 did not read
    assert SR.window_for(2, "SPY") == ("2016-01-04", SR.HOLDOUT_FROM) and SR.window_for(2, "ZZZZ") is None
    assert SR.window_for(2, "AAPL", holdout=True) == (SR.HOLDOUT_FROM, None)
    assert SR.window_for(1, "ANYTHING") == (SR.SEARCH_FROM, SR.HOLDOUT_FROM)  # batch 1 takes the names it is given
    idx = pd.date_range("2019-12-30 09:30", periods=4, freq="1D")
    f = pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}, index=idx)
    trade, ref = SR._cut(2, {"AAPL": f, "ABBV": f, "SPY": f, "ZZZZ": f})
    assert set(trade) == {"AAPL", "ABBV"} and set(ref) == {"SPY"}             # SPY is read, not traded
    assert len(trade["AAPL"]) == 2 and len(trade["ABBV"]) == 4 and trade["AAPL"].index.max() < pd.Timestamp("2020-01-01")
    # the market filter reads the reference bars when SPY is not among the traded names
    from abg.research_bot.families import orb_plus as OP
    bars = synthetic_minute(n_days=60, syms=3, seed=4)
    spy = bars.pop("SYN3")
    assert orb_plus(bars, {"spy_agree": True}) == []
    OP.REF["SPY"] = spy
    try:
        with_ref = orb_plus(bars, {"spy_agree": True})
    finally:
        OP.REF.clear()
    assert with_ref and {s.symbol for s in with_ref} <= {"SYN1", "SYN2"}
    assert [(s.symbol, s.ts) for s in with_ref] == [(s.symbol, s.ts) for s in orb_plus({**bars, "SPY": spy}, {"spy_agree": True}) if s.symbol != "SPY"]
