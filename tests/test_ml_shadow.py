"""The ML layer in shadow: the script's training rows are purged, and the read side scores past runs."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


def _panel(n_days=900, n=40, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=n_days)
    cols = [f"S{i:02d}" for i in range(n)] + ["SPY"]
    r = pd.DataFrame(rng.normal(0.0003, 0.02, (n_days, n + 1)), index=idx, columns=cols)
    close = 50 * (1 + r).cumprod()
    vol = pd.DataFrame(1e6, index=idx, columns=cols)
    return SimpleNamespace(close=close, volume=vol, eligible=pd.DataFrame(True, index=idx, columns=cols), dates=idx)


def test_training_rows_never_reach_past_the_scoring_day():
    pytest.importorskip("sklearn")
    import ml_shadow as S
    p = _panel()
    D, fcols, now, dates = S.build(p, "SPY", {"SPY"})
    assert 20 <= len(now) <= 40 and set(fcols) == set(S.LABELS)
    assert len(D) > 0 and D["y"].notna().all()
    pos = {d: i for i, d in enumerate(dates)}
    assert max(pos[d] for d in D["date"]) + S.H + 1 < len(dates) - 1   # every target closed before the scoring day


def test_reasons_name_the_inputs_that_move_the_score():
    pytest.importorskip("sklearn")
    import ml_shadow as S
    from ml_study import make_models
    p = _panel()
    D, fcols, now, _ = S.build(p, "SPY", {"SPY"})
    mdl = make_models("reg")["gbm"]().fit(D[fcols].to_numpy(), D["y"].to_numpy())
    rs = S.reasons(mdl, now.iloc[0], fcols)
    assert len(rs) == S.REASONS and all(set(r) == {"input", "label", "rank", "effect"} for r in rs)
    assert abs(rs[0]["effect"]) >= abs(rs[-1]["effect"])


def test_record_scores_a_run_after_21_sessions(tmp_path):
    from abg.stocks import ml_shadow as MS
    p = _panel(n_days=120)
    frame = lambda s: p.close[[s]].rename(columns={s: "close"}) if s in p.close else pd.DataFrame()  # noqa: E731
    day = str(p.dates[60].date())
    syms = [c for c in p.close.columns if c != "SPY"]
    fut = {s: float(p.close[s].iloc[61 + 21] / p.close[s].iloc[61] - 1) for s in syms}
    scores = dict(fut)                                       # a perfect forecast
    top = sorted(syms, key=lambda s: -scores[s])[:8]
    d = MS.folder(tmp_path)
    d.mkdir(parents=True)
    with (d / "log.jsonl").open("w") as f:
        f.write(json.dumps({"as_of": day, "version": "v", "top": top, "scores": scores}) + "\n")
        f.write(json.dumps({"as_of": str(p.dates[-3].date()), "version": "v", "top": top, "scores": scores}) + "\n")
    rec = MS.record(tmp_path, frame)
    assert rec["months"] == 1 and len(rec["scored_runs"]) == 1          # the recent run is not scored yet
    run = rec["scored_runs"][0]
    assert run["ic"] == pytest.approx(1.0) and run["excess"] > 0
    assert MS.record(tmp_path / "none", frame)["note"].startswith("not in data")


def test_for_symbol():
    from abg.stocks import ml_shadow as MS
    lat = {"as_of": "2026-12-01", "scores": {"AAA": [0.1, 0.95]}, "top": [{"symbol": "AAA", "reasons": [1]}],
           "version": {"id": "x"}, "label": "research, not a signal"}
    assert MS.for_symbol(lat, "aaa")["in_top"] and MS.for_symbol(lat, "aaa")["reasons"] == [1]
    assert MS.for_symbol(lat, "ZZZ")["scored"] is False and MS.for_symbol(None, "AAA") is None
