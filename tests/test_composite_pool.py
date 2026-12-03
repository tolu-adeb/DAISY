"""The 2020-pool composite test: who is in the pool, the sector groups, the late start. Made-up tickers."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import composite_pool_test as P  # noqa: E402
import composite_test as C  # noqa: E402
from test_composite import _spec, _world  # noqa: E402


def test_pool_is_who_was_in_on_the_day():
    rows = [("AAA", "2010-01-04", None), ("BBB", "2015-03-02", "2021-06-01"), ("CCC", "2020-01-03", None),
            ("DDD", "2001-01-02", "2020-01-02"), ("EEE", "1999-01-04", "2005-01-03"), ("EEE", "2019-06-03", None)]
    assert P.pool_on(rows, "2020-01-02") == ["AAA", "BBB", "EEE"]            # later dropped BBB stays; DDD left that day


def test_sic_groups_and_alpaca_bars():
    assert P.sic_group(7372) == "technology" and P.sic_group("6798") == "real estate" and P.sic_group(6021) == "financials"
    assert P.sic_group(2834) == "health care" and P.sic_group(3711) == "industrials and materials" and P.sic_group(9995) == "other"
    assert P.sic_group(None) is None and P.sic_group("") is None
    s = P.bars_frame({"bars": [{"t": "2019-01-03T05:00:00Z", "c": 11.0}, {"t": "2019-01-02T05:00:00Z", "c": 10.0}]})
    assert list(s.index) == [pd.Timestamp("2019-01-02"), pd.Timestamp("2019-01-03")] and P.bars_frame({}).empty


def test_spec_differs_only_where_stated_and_scores_start_late():
    same = {k for k in C.SPEC if C.SPEC[k] == P.SPEC.get(k)}
    assert set(C.SPEC) - same == {"book", "trials_before"} and P.SPEC["trials_before"] == 77 and C.t_bar(P.SPEC) > C.t_bar()
    assert P.fingerprint() != C.fingerprint()
    close, spy, recs, sectors = _world()
    sc = C.scores(close, recs, sectors, _spec(score_from="2016-01-01"))
    assert sc.loc[:"2015-12-31"].notna().sum().sum() == 0 and sc.loc["2016-01-29"].notna().sum() == 40
