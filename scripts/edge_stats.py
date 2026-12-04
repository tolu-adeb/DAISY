"""Shared statistics for the edge search (docs/29, protocol v3.2, Toluwani yes Dec 4 2026 10:00 AM ET; docs/30 changes 1 and 3).

  alpha_t_vs_spy   t of the intercept of daily excess returns regressed on SPY's excess returns, Newey-West errors:
                   "does it add something to SPY", replacing "does it beat cash" as the statistic gated at the ledger bar
  sharpe_diff_t    Jobson-Korkie with Memmel's correction: is its Sharpe above SPY's on the same days
  deflated_sharpe  Bailey and Lopez de Prado (2014): probability the true Sharpe is above the best of N unskilled trials,
                   given skew, kurtosis, length and the spread of Sharpes across trials; replaces the Monte Carlo gate
All gates compare unrounded numbers; round only for display.
"""
from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pandas as pd

ND = NormalDist()


def _nw_var(u: np.ndarray, X: np.ndarray, lags: int) -> np.ndarray:
    n = len(u)
    Xu = X * u[:, None]
    S = Xu.T @ Xu
    for L in range(1, lags + 1):
        w = 1 - L / (lags + 1)
        G = Xu[L:].T @ Xu[:-L]
        S += w * (G + G.T)
    XtX_inv = np.linalg.inv(X.T @ X)
    return XtX_inv @ S @ XtX_inv


def alpha_t_vs_spy(r: pd.Series, spy: pd.Series, rf: pd.Series) -> dict:
    """Daily OLS of book excess on SPY excess; alpha annualised, Newey-West t (lags = floor(4 (n/100)^(2/9)))."""
    d = pd.DataFrame({"y": r, "x": spy}).dropna()
    f = rf.reindex(d.index).fillna(0.0)
    y, x = (d["y"] - f).to_numpy(), (d["x"] - f).to_numpy()
    n = len(y)
    if n < 252:
        return {"note": "not in data"}
    X = np.column_stack([np.ones(n), x])
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    u = y - X @ b
    lags = int(math.floor(4 * (n / 100) ** (2 / 9)))
    V = _nw_var(u, X, lags)
    t = float(b[0] / math.sqrt(V[0, 0]))
    resid_sd = float(u.std() * math.sqrt(252))
    return {"alpha_pa": float(b[0] * 252), "beta": float(b[1]), "alpha_t": t, "info_ratio": float(b[0] * 252 / resid_sd) if resid_sd else None,
            "n": n, "nw_lags": lags}


def sharpe_diff_t(r: pd.Series, spy: pd.Series, rf: pd.Series) -> dict:
    d = pd.DataFrame({"a": r, "b": spy}).dropna()
    f = rf.reindex(d.index).fillna(0.0)
    a, b = d["a"] - f, d["b"] - f
    n = len(a)
    if n < 252 or a.std() == 0 or b.std() == 0:
        return {"note": "not in data"}
    sa, sb = a.mean() / a.std(), b.mean() / b.std()
    rho = float(a.corr(b))
    var = (2 - 2 * rho + 0.5 * (sa ** 2 + sb ** 2 - 2 * sa * sb * rho ** 2)) / n
    return {"sharpe_diff_pa": float((sa - sb) * math.sqrt(252)), "sharpe_diff_t": float((sa - sb) / math.sqrt(var)), "corr_spy": rho}


def deflated_sharpe(r: pd.Series, rf: pd.Series, n_trials: int, trial_sharpe_sd_pa: float) -> dict:
    x = (r - rf.reindex(r.index).fillna(0.0)).dropna()
    n = len(x)
    if n < 252 or x.std() == 0:
        return {"note": "not in data"}
    sr = float(x.mean() / x.std())
    g = 0.5772156649
    v = max(trial_sharpe_sd_pa, 0.05) / math.sqrt(252)
    sr0 = v * ((1 - g) * ND.inv_cdf(1 - 1 / n_trials) + g * ND.inv_cdf(1 - 1 / (n_trials * math.e)))
    skew, kurt = float(x.skew()), float(x.kurt() + 3)
    den = max(1 - skew * sr + (kurt - 1) / 4 * sr ** 2, 1e-9)
    return {"dsr": ND.cdf((sr - sr0) * math.sqrt(n - 1) / math.sqrt(den)), "sr0_pa": sr0 * math.sqrt(252),
            "n_trials": n_trials, "trial_sharpe_sd_pa": trial_sharpe_sd_pa}


def bonferroni_bar(trials: int, alpha: float = 0.05) -> float:
    return ND.inv_cdf(1 - alpha / (2 * trials))
