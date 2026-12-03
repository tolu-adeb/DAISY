"""The ML layer beyond the S&P core: live, out-of-sample scoring of one name, and the ML page's numbers."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


def _panel(n_days=1900, n=40, seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2019-01-01", periods=n_days)
    cols = [f"S{i:02d}" for i in range(n)] + ["SPY"]
    r = pd.DataFrame(rng.normal(0.0003, 0.02, (n_days, n + 1)), index=idx, columns=cols)
    close = 50 * (1 + r).cumprod()
    vol = pd.DataFrame(rng.uniform(0.8e6, 1.2e6, (n_days, n + 1)), index=idx, columns=cols)
    return SimpleNamespace(close=close, volume=vol, eligible=pd.DataFrame(True, index=idx, columns=cols), dates=idx)


def test_one_name_inputs_match_the_study_definitions():
    from ml_study import stock_features
    from abg.stocks import ml_shadow as MS
    p = _panel(n_days=400, n=3)
    F = stock_features(p, ["S00", "S01", "S02"], "SPY")
    one = MS.features_one(p.close["S01"], p.volume["S01"], p.close["SPY"])
    assert set(F) == set(MS.LABELS)
    for k, df in F.items():
        assert one[k] == pytest.approx(float(df["S01"].iloc[-1]), rel=1e-9), k


def test_rank_in_places_a_new_name_in_the_cross_section():
    from abg.stocks.ml_shadow import rank_in
    vals = [1.0, 2.0, 3.0, 4.0]
    assert rank_in(vals, 0.5) == pytest.approx(1 / 5 - 0.5) and rank_in(vals, 9) == pytest.approx(5 / 5 - 0.5)
    assert rank_in(vals, 2.5) == pytest.approx(3 / 5 - 0.5)
    assert rank_in(vals, None) == 0.0 and rank_in([], 1.0) == 0.0          # a missing input sits in the middle


@pytest.fixture(scope="module")
def shadow(tmp_path_factory):
    """A shadow run on made-up names, written the way scripts/ml_shadow.py writes it."""
    pytest.importorskip("sklearn")
    joblib = pytest.importorskip("joblib")
    import ml_shadow as S
    from ml_study import make_models
    from abg.stocks import ml_shadow as MS
    tmp = tmp_path_factory.mktemp("ml")
    p = _panel()
    b = S.build_all(p, "SPY", {"SPY"})
    make = make_models("reg")["gbm"]
    mdl = make().fit(b["D"][b["fcols"]].to_numpy(), b["D"]["y"].to_numpy())
    score = pd.Series(mdl.predict(b["now"][b["fcols"]].to_numpy()), index=b["now"].index).sort_values(ascending=False)
    pct = score.rank(pct=True)
    last = str(b["dates"][-1].date())
    d = MS.folder(tmp)
    d.mkdir(parents=True)
    (d / "latest.json").write_text(json.dumps({
        "as_of": last, "version": {"id": "vtest", "horizon_sessions": 21}, "universe": len(score), "top_n": 8, "label": "research, not a signal",
        "top": [{"symbol": t, "score": float(score[t]), "pct": float(pct[t]), "reasons": S.reasons(mdl, b["now"].loc[t], b["fcols"])} for t in score.index[:8]],
        "scores": {t: [float(score[t]), float(pct[t])] for t in score.index}, "importance": S.importance(mdl, b["now"], b["fcols"])}))
    (d / "xsec.json").write_text(json.dumps(S.xsec(b["raw_now"], score, b["fcols"], last, "vtest")))
    joblib.dump(mdl, d / "model.joblib")
    (d / "history.json").write_text(json.dumps(S.history(b, make)))
    rng = np.random.default_rng(9)
    extra = {"ZZNEW": 20 * (1 + pd.Series(rng.normal(0.0005, 0.03, len(p.dates)), index=p.dates)).cumprod(),
             "ZZSHORT": 3 * (1 + pd.Series(rng.normal(0, 0.03, 150), index=p.dates[-150:])).cumprod()}

    def frame(s):
        if s in p.close:
            return pd.DataFrame({"close": p.close[s], "volume": p.volume[s]})
        if s in extra:
            return pd.DataFrame({"close": extra[s], "volume": 2e5})
        return pd.DataFrame()
    return SimpleNamespace(dir=tmp, frame=frame, last=last, score=score)


def test_history_scores_only_closed_months_walk_forward(shadow):
    h = json.loads((shadow.dir / "ml_shadow" / "history.json").read_text())
    assert h["months"] and all(len(m["q"]) == 5 and -1 <= m["ic"] <= 1 for m in h["months"])
    assert int(h["months"][0]["d"][:4]) >= h["first_test_year"]
    assert h["months"][-1]["d"] < shadow.last                              # its forward month had to close first


def test_a_name_outside_the_core_is_scored_live_and_flagged(shadow):
    from abg.stocks import ml_shadow as MS
    v = MS.for_any(shadow.dir, shadow.frame, "zznew")
    assert v["scored"] and v["live"] and v["out_of_sample"] and 0 < v["pct"] < 1 and v["version"] == "vtest"
    assert v["as_of"] == shadow.last and len(v["reasons"]) == 3 and "research, not a signal" in v["label"]
    assert any("outside the names the model learned on" in f for f in v["flags"])
    assert any("$20M-a-day floor" in f for f in v["flags"])                # it trades $4M a day
    assert MS.for_any(shadow.dir, shadow.frame, "ZZNEW") == v              # the day's cached reading
    log = (shadow.dir / "ml_shadow" / "live_log.jsonl").read_text().splitlines()
    assert len(log) == 1 and json.loads(log[0])["symbol"] == "ZZNEW"       # logged once, to be judged later
    s = MS.for_any(shadow.dir, shadow.frame, "ZZSHORT")
    assert s["scored"] and any("short history" in f for f in s["flags"]) and any("under the model's $5 floor" in f for f in s["flags"])
    inside = shadow.score.index[0]
    got = MS.for_any(shadow.dir, shadow.frame, inside)
    assert got["scored"] and got["live"] is False and got["out_of_sample"] is False and got["in_top"]
    etf = MS.score_live(shadow.dir, lambda x: shadow.frame("ZZNEW" if x == "ZZETF" else x), "ZZETF", non_stock=["ZZETF"])
    assert etf["scored"] and any("an ETF or index" in f for f in etf["flags"])
    none = MS.for_any(shadow.dir, shadow.frame, "NOBARS")
    assert none["scored"] is False and "not in data" in none["why"]


def test_live_scoring_waits_for_the_model_file(tmp_path):
    from abg.stocks import ml_shadow as MS
    assert MS.for_any(tmp_path, lambda s: pd.DataFrame(), "ZZNEW") is None          # the model has never run here
    d = MS.folder(tmp_path)
    d.mkdir(parents=True)
    (d / "latest.json").write_text(json.dumps({"as_of": "2026-12-01", "scores": {"AAA": [0.1, 0.9]}, "version": {"id": "x"}}))
    v = MS.for_any(tmp_path, lambda s: pd.DataFrame(), "ZZNEW")
    assert v["scored"] is False and "not in data" in v["why"]


def test_the_page_payload(shadow):
    from abg.stocks import ml_shadow as MS
    MS.for_any(shadow.dir, shadow.frame, "ZZNEW")
    pg = MS.page(shadow.dir, shadow.frame)
    bt = pg["backtest"]
    assert pg["latest"] and "scores" not in pg["latest"] and len(pg["scores"]) == pg["latest"]["universe"]
    assert sum(pg["distribution"]["counts"]) == len(pg["scores"]) and len(pg["inputs"]) == 15
    assert bt["periods"]["all"]["months"] == len(bt["months"]) == sum(y["months"] for y in bt["years"])
    assert bt["periods"]["all"]["months"] == bt["periods"]["before_split"]["months"] + bt["periods"]["since_split"]["months"]
    m = bt["months"]
    assert m[10]["ic_roll"] is None and m[11]["ic_roll"] == pytest.approx(sum(x["ic"] for x in m[:12]) / 12, abs=1e-4)
    assert m[-1]["top_cum"] == pytest.approx(float(np.prod([1 + x["top"] for x in m])), rel=1e-3)
    assert len(bt["periods"]["all"]["groups"]) == 5 and abs(sum(bt["periods"]["all"]["groups"])) < 1e-3   # the five groups average out
    al = bt["periods"]["all"]
    assert al["vs_names_month"] == pytest.approx(sum(x["top"] - x["univ"] for x in m) / len(m), abs=1e-5)   # the fairer comparison
    assert all(y["vs_names"] == pytest.approx(y["top"] - y["names"], abs=1e-4) for y in bt["years"]) and bt["fair_note"] and bt["year_note"]
    assert pg["live"]["ready"] and {n["symbol"] for n in pg["live"]["names"]} == {"ZZNEW", "ZZSHORT", "ZZETF"}
    assert all(n["fwd"] is None for n in pg["live"]["names"])                # not known until 21 sessions later
    assert "research, not a signal" in pg["label"]
    empty = MS.page(shadow.dir / "none", shadow.frame)
    assert empty["latest"] is None and empty["backtest"] is None and empty["empty"].startswith("not in data")
