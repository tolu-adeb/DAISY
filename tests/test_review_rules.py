"""Review changes 3 and 6 (adopted Dec 12 2026): bootstrap drawdown range and the size-neutral regime check."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import laptop_batch19 as B19  # noqa: E402
import laptop_regimes as LR  # noqa: E402


def _series(seed, mu, sd, start="2000-01-03", end="2024-12-31"):
    idx = pd.bdate_range(start, end)
    return pd.Series(np.random.default_rng(seed).normal(mu, sd, len(idx)), idx)


def test_regime_verdict_is_the_same_at_any_size():
    spy, rf = _series(1, 0.0003, 0.012), pd.Series(0.00005, _series(1, 0, 1).index)
    r = rf + _series(2, 0.0004, 0.006) - 0.1 * (spy - rf)
    one = LR.regime_score(r, rf, spy)
    for k in (2, 3):
        rk = rf + k * (r - rf)
        assert LR.regime_score(rk, rf, spy)["robust"] == one["robust"] and LR.regime_score(rk, rf, spy)["down_corr"] == one["down_corr"]
    assert "robust_old" in one


def test_drop_range_tiers():
    calm = _series(3, 0.0005, 0.004, "2020-01-02")
    wild = _series(4, 0.0005, 0.03, "2020-01-02")
    a, b = B19.dd_range(calm), B19.dd_range(wild)
    assert a["dd_tier"] == "inside" and a["dd_boot_p95"] <= a["dd_boot_median"] <= 0
    assert b["dd_tier"] == "outside" and B19.dd_range(calm[:100])["dd_tier"] == "not in data"
    assert B19.dd_range(calm) == a                                     # fixed seed: same answer each run
