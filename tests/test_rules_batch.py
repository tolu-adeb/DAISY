"""Rules batch 1: the judge, the registration guard, and that every override reaches the config. Made-up numbers."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import rules_batch as RB  # noqa: E402


def _m(wf_sh, wf_dd, is_sh, oos_sh):
    return {"wf": {"sharpe": wf_sh, "max_dd": wf_dd}, "is": {"sharpe": is_sh}, "oos": {"sharpe": oos_sh}}


def test_the_judge_needs_all_three():
    base = _m(0.27, -0.15, 0.40, 0.30)
    assert RB.judge(base, _m(0.32, -0.17, 0.41, 0.31))["verdict"] == "passes"
    j = RB.judge(base, _m(0.31, -0.15, 0.50, 0.50))
    assert j["verdict"] == "fails" and j["checks"] == {"wf_sharpe": False, "wf_drawdown": True, "both_halves": True}
    assert RB.judge(base, _m(0.40, -0.18, 0.50, 0.50))["checks"]["wf_drawdown"] is False    # 3 points deeper
    assert RB.judge(base, _m(0.40, -0.15, 0.39, 0.60))["checks"]["both_halves"] is False    # worse before 2021
    assert RB.judge(base, _m(None, -0.15, 0.5, 0.5))["verdict"] == "fails" and RB.judge(base, _m(float("nan"), -0.1, 1, 1))["passed"] == 2


def test_overrides_reach_the_config_and_defaults_are_the_live_rules():
    from abg.tradebook.common.config import with_overrides
    cfg = {"stress": {"enabled": True, "min_days": 10}, "books": {"trend_pullback": {}, "mean_reversion": {}, "xs_momentum": {}}}
    got = {k: with_overrides(cfg, ov) for k, ov in RB.SPEC["variants"].items()}
    assert got["crisis_off"]["stress"]["enabled"] is False and got["crisis_short"]["stress"]["min_days"] == 3
    assert got["hold_through_regime"]["books"]["mean_reversion"]["exit_on_regime"] is False
    assert got["hold_through_regime"]["books"]["trend_pullback"]["exit_on_regime"] is False
    assert got["weekly_momentum"]["books"]["xs_momentum"]["clock"] == "week"
    assert cfg["stress"] == {"enabled": True, "min_days": 10} and len(RB.SPEC["variants"]) == RB.SPEC["trials"]


def test_a_run_needs_registration(tmp_path, monkeypatch):
    doc = tmp_path / "29.md"
    doc.write_text(f"Rules batch 1 fingerprint: `{RB.fingerprint()}`")
    assert RB.registered(doc) == RB.fingerprint()
    monkeypatch.setattr(RB, "DOC", tmp_path / "missing.md")
    with pytest.raises(SystemExit) as e:
        RB.main(["run"])
    assert "not registered" in str(e.value)


def test_measure_on_a_small_made_up_panel(tmp_path):
    import warnings
    from abg.stocks import research as R
    from abg.tradebook.common.config import with_overrides
    from test_stocks import make_cfg, make_store
    st, u = make_store(tmp_path, n_stocks=10, days=1900)
    cfg = make_cfg(u)
    cfg["start"] = "2019-12-31"
    wf = lambda lab, grid, first_test_year, registry: R.walk_forward(lab, grid, first_test_year=first_test_year,    # noqa: E731
                                                                       registry=registry, min_train_years=3)
    grid = {"books.xs_momentum.top_n": [5]}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        panel = st.panel(u.core(), benchmark="SPY", min_bars=250, warn=False)
        base = RB.measure(R.Lab, wf, grid, cfg, panel, 2024, str(tmp_path / "t.csv"))
        week = RB.measure(R.Lab, wf, grid, with_overrides(cfg, RB.SPEC["variants"]["weekly_momentum"]), panel, 2024, str(tmp_path / "t.csv"))
    assert base["wf"]["skipped"] is None and base["wf"]["sharpe"] is not None and set(base["is"]) == {"cagr", "sharpe", "max_dd"}
    assert week["trades"] != base["trades"] or week["all"] != base["all"]       # the weekly clock really changes the run
    assert RB.judge(base, week)["verdict"] in ("passes", "fails")
    st.close()
