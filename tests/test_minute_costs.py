"""Measured spread costs (abg/minute/costs.py) and the tradebook's opt-in costs.spread_model."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

pytest.importorskip("pyarrow")

from abg.minute.costs import SpreadCosts, from_config
from abg.minute.quotes import quote_minutes, quotes_path

NY = "America/New_York"


def _quotes_store(root: Path, ticker: str, days: list[date], spread_open: float, spread_rest: float, mid=100.0):
    """Quote bars where the first 5 RTH minutes have spread_open and the rest spread_rest (dollars)."""
    rows = []
    for d in days:
        for m in pd.date_range(f"{d} 09:30", f"{d} 15:59", freq="1min", tz=NY):
            sp = spread_open if m.strftime("%H:%M") < "09:35" else spread_rest
            rows.append({"t": m.tz_convert("UTC").isoformat(), "bp": mid - sp / 2, "ap": mid + sp / 2})
    q = quote_minutes(pd.DataFrame(rows))
    p = quotes_path(root, ticker)
    p.parent.mkdir(parents=True, exist_ok=True)
    q.to_parquet(p, index=False)


def test_measured_median_and_flat(tmp_path):
    _quotes_store(tmp_path, "AAA", [date(2024, 1, 3)], spread_open=0.04, spread_rest=0.01)
    pd.DataFrame({"ticker": ["AAA", "BBB"], "rth_spread_bps_median": [2.0, 3.0]}).to_csv(tmp_path / "quotes_qa.csv", index=False)
    c = SpreadCosts(tmp_path, fallback_bps=5.0)
    bps, src = c.half_spread_bps("AAA", date(2024, 1, 3))
    assert src == "measured" and bps == pytest.approx(2.0, rel=1e-3)          # 4 bps at the open, halved
    assert SpreadCosts(tmp_path, at="day").half_spread_bps("AAA", date(2024, 1, 3))[0] == pytest.approx(
        (5 * 4 + 385 * 1) / 390 / 2, rel=1e-3)
    assert c.half_spread_bps("AAA", date(2024, 1, 4)) == (1.0, "ticker_median")   # day not sampled
    assert c.half_spread_bps("BBB", "2024-01-03") == (1.5, "ticker_median")
    assert c.half_spread_bps("CCC", date(2024, 1, 3)) == (5.0, "flat")              # no quotes at all
    assert dict(c.usage) == {"measured": 1, "ticker_median": 2, "flat": 1}
    assert SpreadCosts(tmp_path, extra_bps=1.0).half_spread_bps("BBB", date(2024, 1, 3))[0] == 2.5


def test_from_config(tmp_path):
    assert from_config({"slippage_bps": 5.0}) is None
    c = from_config({"slippage_bps": 7.0, "spread_model": {"enabled": True, "dir": str(tmp_path), "at": "day"}})
    assert c.fallback_bps == 7.0 and c.at == "day"
    with pytest.raises(ValueError):
        from_config({"spread_model": {"enabled": True}})


def _panel(tickers, n=320, seed=5):
    from abg.tradebook.stocks.data import Panel
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2023-01-02", periods=n)
    close = pd.DataFrame({t: 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.015, n))) for t in tickers}, index=idx)
    op = close.shift(1).fillna(close.iloc[0]) * (1 + rng.normal(0, 0.002, close.shape))
    hi = np.maximum(op, close) * 1.005
    lo = np.minimum(op, close) * 0.995
    vol = pd.DataFrame(1e6, index=idx, columns=tickers)
    elig = pd.DataFrame(True, index=idx, columns=tickers)
    return Panel(op, hi, lo, close, vol, elig, {t: "Tech" for t in tickers}, None)


def test_engine_spread_model_matches_flat_when_spreads_equal(tmp_path):
    """Half spread = 5 bps everywhere must reproduce the flat 5 bps run exactly; other spreads must change it."""
    from abg.tradebook.stocks.engine import Engine
    cfg = yaml.safe_load((Path(__file__).resolve().parents[1] / "configs" / "stocks.yaml").read_text())
    tickers = ["SPY"] + [f"S{i:02d}" for i in range(12)]
    panel = _panel(tickers)
    cfg["costs"] = {"commission_bps": 1.0, "slippage_bps": 5.0, "borrow_bps_per_year": 50}
    flat = Engine(cfg, panel).run()
    assert flat["cost_sources"] is None
    pd.DataFrame({"ticker": tickers, "rth_spread_bps_median": [10.0] * len(tickers)}).to_csv(tmp_path / "quotes_qa.csv", index=False)
    cfg2 = {**cfg, "costs": {**cfg["costs"], "spread_model": {"enabled": True, "dir": str(tmp_path)}}}
    same = Engine(cfg2, panel).run()
    if len(flat["fills"]) == 0:
        pytest.skip("synthetic panel produced no trades")
    pd.testing.assert_series_equal(flat["equity"]["equity"], same["equity"]["equity"])
    assert set(same["cost_sources"]) == {"ticker_median"}
    pd.DataFrame({"ticker": tickers, "rth_spread_bps_median": [40.0] * len(tickers)}).to_csv(tmp_path / "quotes_qa.csv", index=False)
    wide = Engine(cfg2, panel).run()
    assert wide["equity"]["equity"].iloc[-1] < flat["equity"]["equity"].iloc[-1]
