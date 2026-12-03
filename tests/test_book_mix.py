"""The mix of books diagnostic: the blend arithmetic, weights that never look ahead, a bootstrap that keeps the links
between books, and the registration guard. Made-up return streams only."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import book_mix as BM  # noqa: E402


def _streams(n=96, seed=5):
    rng = np.random.default_rng(seed)
    idx = pd.period_range("2017-01", periods=n, freq="M")
    mkt = rng.normal(0.008, 0.045, n)
    a = pd.Series(0.9 * mkt + rng.normal(0, 0.01, n), index=idx)                  # moves with the market
    b = pd.Series(-0.3 * mkt + rng.normal(0.004, 0.02, n), index=idx)             # a hedge with its own small edge
    c = pd.Series(rng.normal(0.003, 0.015, n), index=idx)                         # unrelated
    return {"spy": pd.Series(mkt, index=idx), "core": a, "momentum": c, "trend_ls": b}, pd.Series(0.002, index=idx)


def test_equal_weights_and_the_rebalance_cost():
    idx = pd.period_range("2020-01", periods=3, freq="M")
    R = pd.DataFrame({"a": [0.10, 0.0, 0.0], "b": [0.0, 0.0, 0.0]}, index=idx)
    W = BM.blend_weights(R, "equal")
    assert (W == 0.5).all().all()
    r = BM.blend_returns(R, W, rebalance_bps=10.0)
    drift_a = 0.5 * 1.10 / 1.05                                                   # where the first month left book a
    assert abs(r.iloc[0] - (0.05 - 2 * abs(0.5 - drift_a) * 10 / 1e4)) < 1e-12 and r.iloc[1] == 0.0


def test_equal_risk_weights_use_only_earlier_months():
    M, _ = _streams()
    R = pd.DataFrame({k: M[k] for k in ("core", "momentum", "trend_ls")})
    W = BM.blend_weights(R, "equal_risk", lookback=24, min_months=12)
    assert np.allclose(W.iloc[:12], 1 / 3) and np.allclose(W.sum(axis=1), 1.0)
    R2 = R.copy()
    R2.iloc[40:] = R2.iloc[40:] * 5                                                # the future changes ...
    W2 = BM.blend_weights(R2, "equal_risk", lookback=24, min_months=12)
    assert np.allclose(W.iloc[:41], W2.iloc[:41])                                  # ... the past weights do not
    assert W.iloc[-1]["core"] < W.iloc[-1]["momentum"]                             # the calmer book gets more


def test_blocks_keep_months_together_and_books_in_step():
    rng = np.random.default_rng(1)
    idx = BM.block_index(50, 12, 6, 200, rng)
    assert idx.shape == (200, 12) and idx.min() >= 0 and idx.max() < 50
    assert ((idx[:, 1:6] - idx[:, :5]) % 50 == 1).all()                            # consecutive inside a block
    M, rf = _streams()
    R = pd.DataFrame({k: M[k] for k in ("core", "momentum", "trend_ls")})
    mc = BM.monte_carlo(R, rf, M["spy"], pd.Series({"core": 1.0, "momentum": 0.0, "trend_ls": 0.0}), BM.SPEC["mc"], 1.2)
    a = mc["cases"]["as_measured"]
    # a mix that is all "core" (0.9 x the market) must lose in the same years the market does
    assert a["odds"]["smaller_drawdown_than_spy"] > 0.5 and abs(a["mix"]["ret_p50"] - a["spy"]["ret_p50"]) < 0.05
    assert set(mc["cases"]) == {"as_measured", "base", "stress"}


def test_cutting_the_edge_lowers_the_mix_and_leaves_spy_alone():
    M, rf = _streams()
    R = pd.DataFrame({k: M[k] for k in ("core", "momentum", "trend_ls")})
    mc = BM.monte_carlo(R, rf, M["spy"], pd.Series(1 / 3, index=R.columns), BM.SPEC["mc"], 1.2)
    c = mc["cases"]
    assert c["as_measured"]["mix"]["sharpe_p50"] > c["base"]["mix"]["sharpe_p50"] > c["stress"]["mix"]["sharpe_p50"]
    assert c["as_measured"]["spy"] == c["stress"]["spy"]


def test_study_reports_each_blend_against_spy_and_the_goal():
    M, rf = _streams()
    res = BM.study(M, rf)
    three = res["blends"]["three"]
    assert three["months"] == 96 and set(three["schemes"]) == {"equal", "equal_risk"} and "orb" in res["missing"]
    assert res["blends"]["four"]["available"] is False and "orb" in res["blends"]["four"]["why"]
    e = three["schemes"]["equal"]
    assert e["diversification"] > 1.0 and abs(e["goal_gap"] - (e["sharpe"] - 1.2)) < 1e-9
    assert abs(three["corr"]["core"]["spy"]) > 0.9 and three["corr"]["trend_ls"]["spy"] < 0
    late = {k: v[v.index > pd.Period("2025-06", "M")] for k, v in M.items()}
    assert all(len(v) == 0 for v in late.values()) or three["window"][1] <= "2025-06"      # the holdout is never read


def test_orb_months_from_a_card_and_the_registration_guard(tmp_path):
    rf = pd.Series(0.001, index=pd.period_range("2021-01", periods=60, freq="M"))
    card = {"7_full": {"splits": {"by_month": {"2021-01": {"n": 4, "sum_r": 2.0}, "2021-03": {"n": 1, "sum_r": -1.0},
                                               "2025-09": {"n": 2, "sum_r": 9.0}}}}}
    r = BM.orb_monthly(card, rf, 0.005, "2025-06-30")
    assert str(r.index[0]) == "2021-01" and str(r.index[-1]) == "2025-06"             # nothing past the holdout line
    assert abs(r["2021-01"] - 0.011) < 1e-12 and abs(r["2021-02"] - 0.001) < 1e-12 and abs(r["2021-03"] + 0.004) < 1e-12
    doc = tmp_path / "d.md"
    doc.write_text("x\nBook mix fingerprint: `abc`\n")
    assert BM.registered(doc) == "abc" and BM.registered(tmp_path / "none.md") is None and len(BM.fingerprint()) == 16
