import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sharpe_windows as W  # noqa: E402

TODAY = dt.date(2026, 12, 3)


def _ret(start="2012-01-02", end="2026-11-30", seed=1):
    idx = pd.bdate_range(start, end)
    return pd.Series(np.random.default_rng(seed).normal(0.0005, 0.01, len(idx)), index=idx)


def test_holdout_is_sealed_and_never_read():
    r = _ret()
    rf = pd.Series(0.0, index=r.index)
    t = W.window_table(r, rf, "2025-07-01", TODAY)
    assert t["this_year"]["sharpe"] is None and "sealed" in t["this_year"]["note"]
    assert t["last_year"]["to"] <= "2025-06-30" and "open part only" in t["last_year"]["note"]
    assert t["five_years"]["to"] <= "2025-06-30" and t["ten_years"]["to"] <= "2025-06-30"
    poisoned = r.copy()
    poisoned[poisoned.index >= "2025-07-01"] = 9.9          # the holdout cannot move any number
    assert W.window_table(poisoned, rf, "2025-07-01", TODAY) == t


def test_window_lengths_and_uncertainty():
    r = _ret()
    rf = pd.Series(0.0, index=r.index)
    t = W.window_table(r, rf, "2025-07-01", TODAY)
    assert 1240 <= t["five_years"]["n_days"] <= 1310 and 2580 <= t["ten_years"]["n_days"] <= 2620
    assert t["last_year"]["std_error"] > t["five_years"]["std_error"] > t["ten_years"]["std_error"]
    lo, hi = t["five_years"]["range_95"]
    assert lo < t["five_years"]["sharpe"] < hi


def test_short_history_reads_not_in_data():
    r = _ret(start="2021-01-04")
    rf = pd.Series(0.0, index=r.index)
    t = W.window_table(r, rf, "2025-07-01", TODAY)
    assert t["ten_years"]["sharpe"] is None and "not in data" in t["ten_years"]["note"]
    assert t["five_years"]["sharpe"] is None                 # 4.5 years is not five
    assert "sealed" in W.as_text({"book": t}) and "not in data" in W.as_text({"book": t})


def test_open_holdout_reads_everything():
    r = _ret()
    rf = pd.Series(0.0, index=r.index)
    t = W.window_table(r, rf, "2025-07-01", TODAY, holdout_open=True)
    assert t["this_year"]["sharpe"] is not None and t["this_year"]["from"].startswith("2026")
