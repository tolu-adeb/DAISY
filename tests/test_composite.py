"""The composite score test (book C): records are used only after they are filed, ranks stay inside the sector,
the bands hold, the hedge cancels beta, and the run reads nothing from the holdout. Made-up tickers and numbers."""
import copy
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import composite_test as C  # noqa: E402


def _rec(end, filed, assets=100.0, equity=50.0, gp=20.0, **kw):
    return {"end": end, "filed": filed, "assets": assets, "equity": equity, "gross_profit": gp, "revenue": None, "cost": None,
            "net_income": 5.0, "float": 200.0, "float_date": str((pd.Timestamp(end) - pd.Timedelta(days=180)).date()), **kw}


def test_a_record_is_used_only_after_it_is_filed_and_not_when_stale():
    yrs = [_rec("2018-12-31", "2019-02-20", assets=80.0), _rec("2019-12-31", "2020-02-20")]
    cur, prev = C.record_asof(yrs, pd.Timestamp("2020-02-20"), 550)          # filed that day: not yet usable
    assert cur["end"] == "2018-12-31" and prev is None
    cur, prev = C.record_asof(yrs, pd.Timestamp("2020-02-21"), 550)
    assert cur["end"] == "2019-12-31" and prev["end"] == "2018-12-31"
    assert C.record_asof(yrs, pd.Timestamp("2021-08-31"), 550) == (None, None)  # over 550 days since the year end
    assert C.record_asof(yrs, pd.Timestamp("2019-01-31"), 550) == (None, None)


def test_the_three_record_parts():
    idx = pd.bdate_range("2019-01-01", "2020-06-30")
    close = pd.DataFrame({"AAA": np.linspace(10, 20, len(idx)), "BBB": 10.0, "CCC": 10.0}, index=idx)
    recs = {"AAA": [_rec("2018-12-31", "2019-02-20", assets=80.0), _rec("2019-12-31", "2020-02-20")],
            "BBB": [_rec("2019-12-31", "2020-02-20", gp=None, revenue=90.0, cost=60.0, equity=-5.0)],
            "CCC": [_rec("2019-12-31", "2020-07-15")]}                          # filed after the day: not in data
    d = idx[-1]
    f = C.fundamentals(recs, close, d)
    assert "CCC" not in f.index
    assert f.loc["AAA", "profitability"] == pytest.approx(0.20) and f.loc["BBB", "profitability"] == pytest.approx(0.30)
    assert f.loc["AAA", "low_asset_growth"] == pytest.approx(-0.25) and np.isnan(f.loc["BBB", "low_asset_growth"])
    then = close["AAA"].loc[:"2019-07-04"].iloc[-1]                             # the float date is 180 days before the year end
    assert f.loc["AAA", "value"] == pytest.approx(50.0 / (200.0 * 20.0 / then))
    assert np.isnan(f.loc["BBB", "value"])                                      # negative book equity


def test_ranks_stay_inside_the_sector_unless_it_is_too_small():
    x = pd.Series({"A": 1.0, "B": 2.0, "C": 3.0, "D": 10.0, "E": 20.0, "F": 0.5})
    sec = pd.Series({"A": "tech", "B": "tech", "C": "tech", "D": "banks", "E": "banks", "F": "solo"})
    r = C.group_rank(x, sec, min_group=2)
    assert r["C"] == 1.0 and r["E"] == 1.0 and r["D"] == 0.5                    # D beats all of tech but is last in banks
    assert r["F"] == pytest.approx(1 / 6)                                       # a one-name sector: ranked against everyone
    assert C.group_rank(x, sec, 2, by_sector=False)["D"] == pytest.approx(5 / 6)


def _world(n_names=40, start="2012-01-02", end="2019-12-31", seed=3, edge=0.0004):
    """Names whose drift follows their gross profitability, so the score has something real to find."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, end)
    names = [f"N{i:02d}" for i in range(n_names)]
    q = np.linspace(-1, 1, n_names)
    mkt = rng.normal(0.0003, 0.009, len(idx))
    rets = mkt[:, None] * rng.uniform(0.8, 1.2, n_names) + rng.normal(0, 0.012, (len(idx), n_names)) + edge * q
    close = pd.DataFrame(50 * np.cumprod(1 + rets, axis=0), index=idx, columns=names)
    spy = pd.Series(100 * np.cumprod(1 + mkt), index=idx)
    recs = {}
    for i, s in enumerate(names):
        recs[s] = [_rec(f"{y}-12-31", f"{y + 1}-02-20", assets=100.0 * 1.05 ** (y - 2010), gp=20.0 + 10 * q[i]) for y in range(2010, 2020)]
    sectors = {s: ("left" if i % 2 else "right") for i, s in enumerate(names)}
    return close, spy, recs, sectors


def _spec(**kw):
    sp = copy.deepcopy(C.SPEC)
    sp.update({"min_names": 20, "holdout_from": "2019-01-01"})
    sp["arms"]["long_only"].update({"enter_top_n": 5, "keep_top_n": 10})
    sp.update(kw)
    return sp


def test_scores_never_read_ahead():
    close, spy, recs, sectors = _world()
    sp = _spec()
    full = C.scores(close, recs, sectors, sp)
    day = pd.Timestamp("2016-06-30")
    cut_close = close.loc[:"2016-07-29"].copy()
    later = {s: [r for r in v if r["filed"] < "2016-07-01"] for s, v in recs.items()}
    part = C.scores(cut_close, later, sectors, sp)
    pd.testing.assert_series_equal(full.loc[day], part.loc[day])
    assert full.loc[day].notna().sum() == 40 and full.index[-1] < close.index[-1]


def test_long_only_band_and_market_neutral_hedge():
    close, spy_close, recs, sectors = _world()
    sp = _spec()
    sc = C.scores(close, recs, sectors, sp)
    spy = spy_close.pct_change()
    lo = C.targets(close, sc, spy, "long_only", sp).dropna(how="all")
    assert ((lo > 0).sum(axis=1) == 5).all() and np.allclose(lo.sum(axis=1), 1.0)
    for a, b in zip(lo.index[:-1], lo.index[1:]):                               # a holding leaves only when out of the best 10
        gone = set(lo.columns[(lo.loc[a] > 0) & (lo.loc[b] == 0)])
        assert gone.isdisjoint(sc.loc[b].dropna().sort_values(ascending=False).index[:10])
    mn = C.targets(close, sc, spy, "market_neutral", sp)
    w = mn.dropna(how="all")
    assert np.allclose(w.clip(lower=0).sum(axis=1), 1.0)
    h = -w.clip(upper=0).sum(axis=1)
    assert ((h >= 0.5 - 1e-9) & (h <= 1.5 + 1e-9)).all() and list(mn.attrs["hedge"].values()) == pytest.approx(list(h))
    d = w.index[-1]
    win = close.pct_change().loc[:d].tail(252)
    beta = win.apply(lambda c: c.cov(spy.reindex(win.index))) / spy.reindex(win.index).var()
    assert abs(float((w.loc[d] * beta).sum())) < 0.02                           # the legs' betas cancel on the decision day


def test_study_finds_a_planted_edge_and_reads_nothing_from_the_holdout():
    close, spy, recs, sectors = _world()
    sp = _spec()
    tb = pd.Series(0.01, index=close.index)
    res = C.study(close, spy, recs, sectors, tb, sp=sp)
    mn, lo = res["arms"]["market_neutral"], res["arms"]["long_only"]
    assert mn["full"]["sharpe"] > 0.5 and abs(mn["corr_monthly"]["spy"]) < 0.4 and lo["excess_pa"] > 0
    assert res["series"]["market_neutral"].index[-1] < pd.Timestamp("2019-01-01")
    assert mn["full"]["to"] < "2019-01-01" and res["trials"] == 2 and mn["t_bar"] == C.t_bar(sp)
    wrecked = close.copy()
    wrecked.loc["2019-01-01":] *= 5.0                                           # change every holdout bar
    spy2 = spy.copy()
    spy2.loc["2019-01-01":] *= 0.2
    again = C.study(wrecked, spy2, recs, sectors, tb, sp=sp)
    assert again["arms"]["market_neutral"]["full"] == mn["full"] and again["arms"]["long_only"]["full"] == lo["full"]
    hold = C.study(close, spy, recs, sectors, tb, sp=sp, holdout=True)
    assert hold["series"]["market_neutral"].index[0] >= pd.Timestamp("2019-01-01")


def test_the_bar_rises_with_the_trial_count_and_a_run_needs_registration(tmp_path, monkeypatch):
    assert C.t_bar() == 3.4 and C.t_bar({**C.SPEC, "trials_before": 39}) == 3.23   # docs/26: 41 trials gave 3.23
    doc = tmp_path / "29.md"
    doc.write_text("nothing here")
    assert C.registered(doc) is None
    doc.write_text(f"Composite fingerprint: `{C.fingerprint()}`")
    assert C.registered(doc) == C.fingerprint()
    monkeypatch.setattr(C, "DOC", tmp_path / "missing.md")
    with pytest.raises(SystemExit) as e:
        C.main(["run"])
    assert "not registered" in str(e.value)
