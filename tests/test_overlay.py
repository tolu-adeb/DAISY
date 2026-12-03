"""Shortlist test 1: the leverage overlay rule is real-time and its scoring is honest."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import overlay_test as OV  # noqa: E402


def _spy(n=5200, seed=2):
    rng = np.random.default_rng(seed)
    vol = np.where((np.arange(n) // 250) % 4 == 3, 0.025, 0.008)          # calm years and a stormy one
    r = rng.normal(0.0004, vol)
    return pd.Series(100 * np.exp(np.cumsum(r)), index=pd.bdate_range("1993-01-29", periods=n))


def test_weights_use_only_the_past_and_respect_cap_and_trend():
    c = _spy()
    w = OV.weights(c, 2.0)
    assert w.max() <= 2.0 + 1e-9 and w.min() >= 0
    below = c < c.rolling(200).mean()
    assert (w[below] <= 1.0 + 1e-9).all()
    cut = 2000                                       # changing the future does not change past decisions
    c2 = c.copy()
    c2.iloc[cut:] = c2.iloc[cut:] * 3
    assert np.allclose(OV.weights(c2, 2.0).iloc[:cut], w.iloc[:cut])


def test_exposure_rises_only_at_month_ends():
    c = _spy()
    w = OV.weights(c, 2.0)
    me = pd.Series(c.index.to_period("M"), index=c.index)
    end = (me != me.shift(-1))
    ups = w.diff() > 1e-12
    assert not (ups & ~end).any()


def test_study_scores_both_from_the_same_day_and_counts_two_trials():
    c = _spy()
    rf = pd.Series(0.03, index=c.index)
    out = OV.study(c, rf)
    assert out["trials"] == 2 and set(out["arms"]) == {"cap_1.5x", "cap_2x"}
    for a in out["arms"].values():
        assert a["of"] == 4 and a["full"]["from"] == out["spy"]["from"] == out["scored_from"]
        assert a["stress_financing"]["cagr"] <= a["full"]["cagr"]
    assert len(OV.fingerprint()) == 16


def test_v2_sits_at_1x_in_normal_markets_relevers_weekly_and_is_registered_separately():
    c = _spy()
    w = OV.weights_v2(c, 3.0)
    live = w[w > 0]
    assert (live.round(6) == 1.0).mean() > 0.3                      # 1x is the normal state, not below it
    assert w.max() <= 3.0 + 1e-9
    below = c < c.rolling(200).mean()
    assert (w[below] <= 1.0 + 1e-9).all()
    wk = pd.Series(c.index.to_period("W-FRI"), index=c.index)
    end = wk != wk.shift(-1)
    assert not ((w.diff() > 1e-12) & ~end).any()
    cut = 3000
    c2 = c.copy()
    c2.iloc[cut:] = c2.iloc[cut:] * 0.5
    assert np.allclose(OV.weights_v2(c2, 3.0).iloc[:cut], w.iloc[:cut])
    assert OV.fingerprint("v2") != OV.fingerprint("v1")
    out = OV.study(c, pd.Series(0.03, index=c.index), "v2")
    assert set(out["arms"]) == {"cap_2x", "cap_3x"} and out["trials"] == 2
