"""The month-end flag must not mark the last row of a panel unless the calendar month really ends there
(the live pass's last row is today; a wrong flag ran the monthly books every day)."""
import pandas as pd

from abg.tradebook.stocks.data import last_trading_day_of_month


def _flags(start, end):
    d = pd.bdate_range(start, end)
    d = d[d != pd.Timestamp("2026-11-26")]          # Thanksgiving
    return dict(zip((str(x.date()) for x in d), last_trading_day_of_month(d)))


def test_mid_month_last_row_is_not_month_end():
    f = _flags("2026-11-20", "2026-12-01")
    assert f["2026-11-30"]
    assert not f["2026-12-01"]


def test_last_row_on_real_month_end_is_flagged():
    f = _flags("2026-11-20", "2026-11-30")
    assert f["2026-11-30"]
    assert not f["2026-11-27"]


def test_last_row_before_a_holiday_month_end():
    # 2026-12-31 is a Thursday and a session; a panel ending Dec 30 is not at month end
    f = _flags("2026-12-21", "2026-12-30")
    assert not f["2026-12-30"]
    # 2027-04-30 is a Friday: a panel ending there is at month end
    f = _flags("2027-04-26", "2027-04-30")
    assert f["2027-04-30"]


def test_history_rows_unchanged():
    d = pd.bdate_range("2026-01-01", "2026-06-30")
    old = (pd.Series(d, index=d).dt.to_period("M") != pd.Series(d, index=d).dt.to_period("M").shift(-1)).to_numpy()
    new = last_trading_day_of_month(d)
    assert (old[:-1] == new[:-1]).all()
    assert new[-1]                                   # 2026-06-30 is a Tuesday session at month end


def test_empty():
    assert len(last_trading_day_of_month(pd.DatetimeIndex([]))) == 0


def test_f3_risk_off_is_the_200_day_test_alone_and_the_words_follow_the_settings():
    """F3 (docs/25, approved Dec 3 2026): a wild but rising market is no longer risk-off; a market under its
    200-day average still is. The old setting keeps the old behaviour."""
    import numpy as np
    import pandas as pd
    import yaml
    from pathlib import Path
    from abg.tradebook.stocks.regime import regime_series, rule_words
    cfg = yaml.safe_load((Path(__file__).resolve().parents[1] / "configs" / "stocks.yaml").read_text())["regime"]
    assert cfg["vol_high_pct"] > 1
    idx = pd.bdate_range("2023-01-02", periods=600)
    rng = np.random.default_rng(7)
    r = np.r_[rng.normal(0.0008, 0.004, 560), np.tile([0.04, -0.02], 20)]       # calm climb, then a wild climb
    up = pd.Series(100 * np.cumprod(1 + r), index=idx)
    old = regime_series(up, {**cfg, "vol_high_pct": 0.80})["regime"]
    new = regime_series(up, cfg)["regime"]
    assert (old.iloc[-15:] == "risk_off").all() and (new.iloc[-15:] != "risk_off").all()
    down = pd.Series(np.r_[np.linspace(100, 140, 400), np.linspace(140, 100, 200)], index=idx)
    assert regime_series(down, cfg)["regime"].iloc[-1] == "risk_off"
    assert "Volatility is not part of this test" in rule_words(cfg)
    assert "top 20% of the past year" in rule_words({**cfg, "vol_high_pct": 0.80})
