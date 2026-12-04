"""Cost stress for every candidate (docs/30 change 7; Toluwani yes, Dec 4 2026 10:04 AM ET). Reporting only: no pass
bar reads it.

Given a book's daily net returns and the daily cost drag that was charged inside them (at 1x the registered costs),
it reports Sharpe, return a year and alpha t against SPY at 1x, 2x and 3x costs, and two break-even multiples:
  halves_sharpe   the cost multiple at which the Sharpe falls to half of its 1x value
  zero_excess     the cost multiple at which the return over T-bills falls to zero
A book whose Sharpe halves at under 2x costs rests on the cost assumption more than on its edge.

Getting the cost drag:
  cost_from_rerun(net_with_costs, net_without_costs)   build the book twice (bps set to 0 the second time)
  cost_from_turnover(turnover, bps)                     turnover in units of capital traded that day

    import cost_stress as CS
    res["cost_stress"] = CS.stress(net, CS.cost_from_rerun(net, net0), rf, spy)

Research, not advice.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

MULTS = (1.0, 2.0, 3.0)


def cost_from_rerun(net_with: pd.Series, net_without: pd.Series) -> pd.Series:
    c = (net_without - net_with).reindex(net_with.index)
    return c.fillna(0.0)


def cost_from_turnover(turnover: pd.Series, bps: float | pd.Series) -> pd.Series:
    return (turnover.fillna(0.0) * bps / 1e4).astype(float)


def _sharpe(ex: pd.Series) -> float | None:
    ex = ex.dropna()
    sd = ex.std()
    return float(ex.mean() / sd * math.sqrt(252)) if len(ex) > 20 and sd > 0 else None


def _at(net: pd.Series, cost: pd.Series, m: float) -> pd.Series:
    return net - (m - 1.0) * cost.reindex(net.index).fillna(0.0)


def _solve(f, lo: float = 1.0, hi: float = 1e4, tol: float = 1e-4) -> float | None:
    """Smallest m in [lo, hi] with f(m) <= 0, for f decreasing in m; None if f stays above 0."""
    if f(lo) <= 0:
        return lo
    if f(hi) > 0:
        return None
    while hi - lo > tol * max(1.0, lo):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if f(mid) > 0 else (lo, mid)
    return hi


def stress(net: pd.Series, cost: pd.Series, rf: pd.Series, spy: pd.Series | None = None, mults=MULTS) -> dict:
    net = net.dropna()
    if len(net) < 252:
        return {"note": "not in data"}
    f = rf.reindex(net.index).fillna(0.0)
    c = cost.reindex(net.index).fillna(0.0)
    rows = {}
    try:
        from edge_stats import alpha_t_vs_spy
    except Exception:                                        # reporting only; alpha left out if the module is absent
        alpha_t_vs_spy = None
    for m in mults:
        r = _at(net, c, m)
        ex = r - f
        row = {"sharpe": _sharpe(ex), "excess_pa": float(ex.mean() * 252), "cost_pa": float(c.mean() * 252 * m)}
        if spy is not None and alpha_t_vs_spy is not None:
            a = alpha_t_vs_spy(r, spy, rf)
            row["alpha_t"] = a.get("alpha_t")
            row["alpha_pa"] = a.get("alpha_pa")
        rows[f"{m:g}x"] = row
    s1 = rows[f"{mults[0]:g}x"]["sharpe"]
    ex1, c1 = float((net - f).mean()), float(c.mean())
    half = None
    if s1 is not None and s1 > 0:
        half = _solve(lambda m: (_sharpe(_at(net, c, m) - f) or -1.0) - s1 / 2)
    zero = (1.0 + ex1 / c1) if c1 > 0 and ex1 > 0 else (1.0 if ex1 <= 0 else None)
    return {"by_cost_multiple": rows, "cost_pa_at_1x": c1 * 252,
            "break_even": {"halves_sharpe": half, "zero_excess": zero},
            "rests_on_costs": bool(half is not None and half < 2.0)}


def as_text(name: str, st: dict) -> str:
    if "note" in st:
        return f"{name}: cost stress {st['note']}"
    parts = [f"{k} Sharpe {v['sharpe']:.2f}" if v["sharpe"] is not None else f"{k} Sharpe n/a" for k, v in st["by_cost_multiple"].items()]
    be = st["break_even"]
    h = "never" if be["halves_sharpe"] is None else f"{be['halves_sharpe']:.1f}x"
    z = "never" if be["zero_excess"] is None else f"{be['zero_excess']:.1f}x"
    return f"{name}: {', '.join(parts)}; Sharpe halves at {h} costs, excess return hits zero at {z}"


if __name__ == "__main__":
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2015-01-01", periods=2520)
    gross = pd.Series(rng.normal(0.0004, 0.006, len(idx)), index=idx)
    cost = pd.Series(0.0001, index=idx)
    print(as_text("example", stress(gross - cost, cost, pd.Series(0.0, index=idx))))
