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
