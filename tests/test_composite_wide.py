"""The wide-pool composite test: which assets count, the liquidity floor, bar pages, sector groups. Made-up tickers."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import composite_test as C  # noqa: E402
import composite_wide_test as W  # noqa: E402
from test_composite import _spec, _world  # noqa: E402


def test_which_assets_count_as_common_stock():
    a = lambda sym, ex="NYSE", cls="us_equity": {"symbol": sym, "exchange": ex, "class": cls}   # noqa: E731
    assert W.common_stock(a("ZZQ")) and W.common_stock(a("ZZQQA", "NASDAQ"))
    assert not W.common_stock(a("ZZ.B")) and not W.common_stock(a("ZZQQW", "NASDAQ")) and not W.common_stock(a("ZZQQU"))
    assert not W.common_stock(a("ZZQ", "ARCA")) and not W.common_stock(a("ZZQ", cls="crypto")) and not W.common_stock(a("ZZQQQQ"))


def test_liquidity_floor_uses_only_past_bars():
    idx = pd.bdate_range("2020-01-01", periods=40)
    close = pd.DataFrame({"BIG": 20.0, "PENNY": 2.0, "THIN": 20.0, "LATE": 20.0}, index=idx)
    vol = pd.DataFrame({"BIG": 1e5, "PENNY": 1e7, "THIN": 1e3, "LATE": [1e3] * 30 + [1e6] * 10}, index=idx)
    ok = W.eligible(close, vol)
    assert ok["BIG"].iloc[19:].all() and not ok["BIG"].iloc[:19].any()          # needs 20 sessions first
    assert not ok["PENNY"].any() and not ok["THIN"].any() and not ok["LATE"].iloc[30] and ok["LATE"].iloc[-1]
    cut = W.eligible(close.iloc[:25], vol.iloc[:25])
    pd.testing.assert_frame_equal(ok.iloc[:25], cut)


def test_bar_pages_and_sic_groups():
    close, vol = {}, {}
    n = W.add_bars({"bars": {"ZZQ": [{"t": "2019-01-02T05:00:00Z", "c": 10.0, "v": 5}, {"t": "2019-01-03T05:00:00Z", "c": 11.0}], "YYQ": None}}, close, vol)
    assert n == 2 and close == {"ZZQ": {"2019-01-02": 10.0, "2019-01-03": 11.0}} and vol["ZZQ"]["2019-01-03"] == 0.0 and W.add_bars({}, close, vol) == 0
    assert W.sic_group(7372) == "technology" and W.sic_group("6798") == "real estate" and W.sic_group(6021) == "financials"
    assert W.sic_group(2834) == "health care" and W.sic_group(9995) == "other" and W.sic_group(None) is None


def test_spec_differs_only_where_stated_and_the_floor_reaches_the_scores():
    same = {k for k in C.SPEC if C.SPEC[k] == W.SPEC.get(k)}
    assert set(C.SPEC) - same == {"book", "trials_before"} and W.SPEC["trials_before"] == 77 and C.t_bar(W.SPEC) > C.t_bar()
    close, spy, recs, sectors = _world()
    ok = pd.DataFrame(True, index=close.index, columns=close.columns)
    ok["N00"] = False
    sc = C.scores(close, recs, sectors, _spec(score_from="2016-01-01"), ok)
    assert sc.loc[:"2015-12-31"].notna().sum().sum() == 0 and sc.loc["2016-01-29"].notna().sum() == 39 and sc["N00"].isna().all()
    res = C.study(close, spy, recs, sectors, pd.Series(0.01, index=close.index), sp=_spec(score_from="2016-01-01"), eligible=ok)
    assert res["arms"]["long_only"]["full"]["from"] >= "2016-02-01" and np.isfinite(res["arms"]["market_neutral"]["full"]["sharpe"])
