"""Research switches for the rules batch (docs/29): both default to the live behaviour. Made-up tickers."""
from types import SimpleNamespace

import pandas as pd

from abg.tradebook.stocks.books import MeanReversion, XSMomentum
from abg.tradebook.stocks.data import last_trading_day_of_week


def test_week_end_marks_the_last_session_of_each_week():
    d = pd.bdate_range("2024-03-25", "2024-04-12").delete(4)                   # no session on Friday Mar 29
    got = [str(x.date()) for x, f in zip(d, last_trading_day_of_week(d)) if f]
    assert got == ["2024-03-28", "2024-04-05", "2024-04-12"]
    assert not last_trading_day_of_week(d[:-1])[-1]                             # a Thursday last row is not a week end


def test_momentum_clock_defaults_to_month_end():
    off = SimpleNamespace(month_end=False, week_end=True, ind=None, i=0)
    assert XSMomentum({}).on_close(off) == []                                   # live setting: nothing on a week end
    assert XSMomentum({"clock": "week"}).on_close(SimpleNamespace(month_end=True, week_end=False, ind=None, i=0)) == []


def _ctx(regime):
    one = lambda v: pd.DataFrame({"ZZQ": [v]})                                  # noqa: E731
    ind = SimpleNamespace(close=one(10.0), sma5=one(11.0), rsi2=one(20.0), rsi14=one(20.0))
    pos = SimpleNamespace(shares=5, days_held=1)
    return SimpleNamespace(ind=ind, i=0, positions={"ZZQ": pos}, regime=regime)


def test_regime_exit_is_on_by_default_and_can_be_switched_off():
    book = MeanReversion({"regimes": {"risk_off": 0.0}})
    out = book.on_close(_ctx("risk_off"))
    assert [(o.ticker, o.reason) for o in out] == [("ZZQ", "regime")]
    held = MeanReversion({"regimes": {"risk_off": 0.0}, "exit_on_regime": False}).on_close(_ctx("risk_off"))
    assert held == []                                                           # no forced exit, and no new entries either
