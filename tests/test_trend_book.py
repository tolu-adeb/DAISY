"""Book B (ETF trend): the rule reads only the past, the costs are charged, and the holdout is never read in the search."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import trend_book_test as TB  # noqa: E402


def _closes(n=3600, seed=5, start="2012-01-02"):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=n)
    drift = np.linspace(-0.0004, 0.0008, len(TB.SPEC["universe"]))
    r = rng.normal(drift, 0.01, (n, len(drift)))
    c = pd.DataFrame(100 * np.exp(np.cumsum(r, axis=0)), index=idx, columns=TB.SPEC["universe"])
    c.iloc[:900, -1] = np.nan                                  # one ETF lists later
    return c


RF = pd.Series(0.02, index=pd.bdate_range("2010-01-01", periods=5000))


def test_targets_use_only_the_past_and_fall_on_month_ends():
    c = _closes()
    rf = RF / 252
    t = TB.targets(c, rf, "long_short")
    set_days = t.dropna(how="all").index
    me = pd.Series(c.index.to_period("M"), index=c.index)
    assert all(me[d] != me.shift(-1)[d] for d in set_days) and len(set_days) > 100
    assert t.abs().sum(axis=1).max() <= TB.SPEC["gross_cap"] + 1e-9
    assert t.iloc[:, -1].loc[:c.index[900 + TB.SPEC["min_history"] - 2]].isna().all()     # not held before it has the history
    cut = 2500                                                 # changing the future does not change past decisions
    c2 = c.copy()
    c2.iloc[cut:] = c2.iloc[cut:] * np.linspace(1, 3, len(c2) - cut)[:, None]
    t2 = TB.targets(c2, rf, "long_short")
    pd.testing.assert_frame_equal(t.iloc[:cut - 1], t2.iloc[:cut - 1])
    flat = TB.targets(c, rf, "long_flat")
    assert (flat.fillna(0) >= 0).all().all() and (t.fillna(0) < 0).any().any()


def test_book_trades_a_day_late_pays_costs_and_shorts_earn_when_prices_fall():
    idx = pd.bdate_range("2024-01-01", periods=6)
    c = pd.DataFrame({"A": [100, 100, 100, 90, 90, 90.0]}, index=idx)
    tgt = pd.DataFrame({"A": [np.nan, -1.0, np.nan, np.nan, np.nan, np.nan]}, index=idx)
    sp = {**TB.SPEC, "switch_bps": 10.0, "borrow_pa": 0.0, "spread_pa": 0.0}
    b = TB.book_returns(c, tgt, pd.Series(0.0, index=idx), sp)
    assert np.isnan(b["ret"].iloc[:3]).all()                   # decided on day 1, traded on day 2's close, earns from day 3
    assert b["ret"].iloc[3] == pytest.approx(0.10 - 10 / 1e4)  # short 1x while the price fell 10%, less the entry cost
    assert b["turnover"].iloc[2] == pytest.approx(1.0) and b["gross"].iloc[2] == pytest.approx(1.0)
    b2 = TB.book_returns(c, tgt.assign(A=[np.nan, -1.0, np.nan, np.nan, 0.0, np.nan]), pd.Series(0.0, index=idx), sp)
    assert b2["ret"].iloc[5] < 0 and b2["ret"].iloc[5] == pytest.approx(-b2["turnover"].iloc[5] * 10 / 1e4)   # closing costs 10 bps a unit


def test_search_never_reads_the_holdout_and_counts_two_trials():
    c = _closes()                                              # runs past 2025-07-01
    assert c.index[-1] > pd.Timestamp(TB.SPEC["holdout_from"])
    res = TB.study(c, RF)
    c2 = c.copy()
    c2.loc[c2.index >= TB.SPEC["holdout_from"]] *= 5           # wreck the holdout: the search result must not move
    res2 = TB.study(c2, RF)
    assert res["trials"] == 2 and set(res["arms"]) == {"long_short", "long_flat"}
    for arm in res["arms"]:
        assert res["arms"][arm]["full"] == res2["arms"][arm]["full"]
        assert res["arms"][arm]["full"]["to"] < TB.SPEC["holdout_from"] and res["arms"][arm]["of"] == 3
        assert len(res["arms"][arm]["worst_spy_months"]) == 10
    h = TB.study(c, RF, holdout=True)
    assert h["window"] == "holdout" and h["arms"]["long_short"]["full"]["from"] >= TB.SPEC["holdout_from"]


def test_registration_reads_the_fingerprint_from_the_doc(tmp_path):
    doc = tmp_path / "29.md"
    assert TB.registered(doc) is None
    doc.write_text(f"Trend book fingerprint: `{TB.fingerprint()}`\n")
    assert TB.registered(doc) == TB.fingerprint() and len(TB.fingerprint()) == 16
