"""The calibration script rebuilds the station's range exactly, and a well-behaved series lands ~60% inside."""
import importlib.util
import math
from pathlib import Path

import numpy as np
import pandas as pd

from abg.stocks import station as S

_spec = importlib.util.spec_from_file_location("range_calibration",
                                               Path(__file__).resolve().parents[1] / "scripts" / "range_calibration.py")
RC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RC)


def _series(n=1400, vol=0.015, seed=7):
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2015-01-02", periods=n)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0003, vol, n))), index=days)


def test_range_matches_the_station():
    c = _series()
    h = 21
    cut = c.iloc[:900]                                 # the station's view on day 900
    sc = S.scenarios(list(cut.values), [str(d.date()) for d in cut.index], "X", horizon=h)
    lc = np.log(c)
    roll = (lc - lc.shift(h)).rolling(RC.LOOKBACK, min_periods=RC.LOOKBACK)
    t = cut.index[-1]
    assert math.isclose(math.exp(roll.quantile(0.8)[t]) - 1, sc["bull"]["ret"], abs_tol=1e-4)
    assert math.isclose(math.exp(roll.quantile(0.2)[t]) - 1, sc["bear"]["ret"], abs_tol=1e-4)
    df = RC.outcomes(c, h)                             # no look-ahead: the range on day t uses nothing after t
    assert math.isclose(df.loc[t, "hi"], roll.quantile(0.8)[t], abs_tol=1e-9)


def test_steady_random_walk_lands_inside_about_60_percent():
    frames = {f"S{i}": _series(seed=i) for i in range(30)}
    res = RC.study(frames, 21, None)
    assert 0.55 <= res["all"]["inside"] <= 0.65
    assert abs(res["all"]["above"] - res["all"]["below"]) < 0.06


def test_volatility_jump_shows_as_misses():
    a, b = _series(n=900, vol=0.01), _series(n=500, vol=0.04, seed=3)
    c = pd.concat([a, a.iloc[-1] * b / b.iloc[0]])
    c.index = pd.bdate_range("2015-01-02", periods=len(c))
    res = RC.study({"X": c}, 21, None)
    assert res["all"]["inside"] < 0.5                  # a range built in calm years is too narrow for a storm
    assert res["verdict"]["pass"] is False


def _widen():
    spec = importlib.util.spec_from_file_location(
        "range_widen_test", Path(__file__).resolve().parents[1] / "scripts" / "range_widen_test.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_widening_only_touches_stressed_dates_and_helps_after_a_vol_jump():
    W = _widen()
    names = {}
    for i in range(12):                                   # calm years, then a storm for every name
        a, b = _series(n=1100, vol=0.01, seed=i), _series(n=400, vol=0.035, seed=100 + i)
        c = pd.concat([a, a.iloc[-1] * b / b.iloc[0]])
        c.index = pd.bdate_range("2010-01-04", periods=len(c))
        names[f"S{i}"] = c
    spy = names["S0"]
    stress = W.stress_flag(spy)
    res = W.study(names, stress)
    calm = res["calm"]
    assert calm["before"] == calm["after"]                # nothing changes on calm dates
    st = res["stressed"]
    assert st["after"]["inside"] > st["before"]["inside"]
    assert set(res["verdict"]["checks"]) == {"stressed_better", "stressed_not_too_wide", "all_still_calibrated",
                                             "stressed_oos_better"}
