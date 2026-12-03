"""Machine-learning and forecasting study (docs/26-alpha-study.md, part 2). Run once, on the TEST copy, outside
the live pass, after scripts/alpha_study.py has finished:

    cd ~/abg-next && .venv/bin/pip install -q scikit-learn
    nohup .venv/bin/python scripts/ml_study.py > ~/ml_study.log 2>&1 &

Every model is walk-forward: for each test year it is fit only on rows whose target window ended before that
year began (purged), then scores the year. Hyperparameters are fixed before any result is seen (no tuning).

1. Stock forecasts, monthly: 15 price and volume features per stock (ranked across stocks each month) predict
   the next month's return rank. Models: ridge, gradient-boosted trees, and their average. Scored by the monthly
   information coefficient (IC, rank correlation of forecast and outcome) and by a top-20% long-only portfolio
   with costs, plus the top-minus-bottom spread.
2. SPY forecast, monthly: market features (trend, volatility, VIX term structure, breadth, credit, bonds, gold)
   predict whether SPY beats cash over the next month. Models: logistic regression and gradient-boosted trees.
   Strategy: hold SPY next month when the forecast is above 50%, else the cash ETF.
3. The desk's own ML filter for trend pullback (books.trend_pullback.ml), switched on, against the baseline.

Writes ~/ml_study.json and prints a compact summary. Posts nothing, saves nothing to the desk, refuses the live
data directory. Every number is computed here. Research, not advice.
"""
from __future__ import annotations

import copy
import json
import math
import sys
import time
import warnings
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha_study import LAG, TOP, _pct, rebal_days, run_weights, stats_block  # noqa: E402
from strategy_audit import SPLIT_YEAR, _f, log, summary  # noqa: E402

OUT = Path.home() / "ml_study.json"
RETRAIN = "yearly"     # --retrain monthly: refit at every month end
WINDOW = None          # --window N: learn only from the last N years (rolling), else everything before (anchored)
MARKET = False         # --market-state: add market-state inputs and their products with each stock input
HALFLIFE = None        # --halflife N: weight training rows by age, halving every N years (keeps all history)
PRIOR = None           # --prior N: trials already run, for the multiple-testing bar
PANEL_START = "1995-01-01"   # --panel-start: the desk's own panel_start (2015) would cut the history the store holds
H = 21                 # forecast horizon in sessions (one month)
MIN_TRAIN_YEARS = 4
SEED = 0


# ------------------------------------------------------------------ helpers
def xs_rank(df: pd.DataFrame) -> pd.DataFrame:
    """Rank across stocks each day, scaled to [-0.5, 0.5]; NaN stays NaN."""
    return df.rank(axis=1, pct=True) - 0.5


def spearman(a: pd.Series, b: pd.Series) -> float:
    m = a.notna() & b.notna()
    if m.sum() < 20:
        return float("nan")
    return float(a[m].rank().corr(b[m].rank()))


def auc(y: np.ndarray, p: np.ndarray) -> float:
    y = np.asarray(y).astype(int)
    pos, neg = y.sum(), len(y) - y.sum()
    if pos == 0 or neg == 0:
        return float("nan")
    r = pd.Series(p).rank().to_numpy()
    return float((r[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg))


def make_models(kind: str):
    """Fixed hyperparameters, chosen before any result. Falls back to numpy when scikit-learn is missing."""
    try:
        from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
        from sklearn.linear_model import LogisticRegression, Ridge
    except ImportError:
        return None
    if kind == "reg":
        return {"ridge": lambda: Ridge(alpha=10.0),
                "gbm": lambda: HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                                             min_samples_leaf=200, l2_regularization=1.0,
                                                             random_state=SEED)}
    return {"logit": lambda: LogisticRegression(C=0.5, max_iter=2000),
            "gbm": lambda: HistGradientBoostingClassifier(max_iter=150, learning_rate=0.03, max_leaf_nodes=7,
                                                          min_samples_leaf=100, l2_regularization=1.0,
                                                          random_state=SEED)}


def ridge_np(X, y, lam=10.0):
    Xb = np.c_[np.ones(len(X)), X]
    A = Xb.T @ Xb + lam * np.eye(Xb.shape[1])
    A[0, 0] -= lam
    w = np.linalg.solve(A, Xb.T @ y)
    return w


# ------------------------------------------------------------------ part 1: stock forecasts
def stock_features(panel, stocks, bench) -> dict[str, pd.DataFrame]:
    C = panel.close[stocks]
    V = panel.volume[stocks]
    r = C.pct_change()
    spy = panel.close[bench].pct_change()
    adv20 = (C * V).rolling(20, min_periods=15).mean()
    adv252 = (C * V).rolling(252, min_periods=200).mean()
    up = r.clip(lower=0).rolling(14, min_periods=14).mean()
    dn = (-r.clip(upper=0)).rolling(14, min_periods=14).mean()
    cov = r.rolling(252, min_periods=200).cov(spy)
    beta = cov.div(spy.rolling(252, min_periods=200).var(), axis=0)
    return {
        "r5d": C / C.shift(5) - 1, "r1m": C / C.shift(21) - 1, "r3m": C / C.shift(63) - 1,
        "r6m": C / C.shift(126) - 1, "r12_1": C.shift(21) / C.shift(252) - 1,
        "vol1m": r.rolling(21, min_periods=15).std(), "vol12m": r.rolling(252, min_periods=200).std(),
        "hi52": C / C.rolling(252, min_periods=200).max(), "lo52": C / C.rolling(252, min_periods=200).min(),
        "sma200": C / C.rolling(200, min_periods=200).mean() - 1, "rsi14": up / (up + dn),
        "adv_trend": adv20 / adv252, "size_adv": np.log(adv20.where(adv20 > 0)),
        "beta": beta, "maxret1m": r.rolling(21, min_periods=15).max(),
    }


def fit_points(dates: pd.DatetimeIndex, first_test: int) -> list[pd.Timestamp]:
    """When the models are refit: the first session of each test year, or every month end (--retrain monthly)."""
    d = dates[dates.year >= first_test]
    if RETRAIN == "monthly":
        return list(rebal_days(d, "M"))
    return [d[d.year == y][0] for y in sorted(set(d.year))]


def in_window(ts: pd.Series | pd.DatetimeIndex, f: pd.Timestamp):
    if not WINDOW:
        return np.ones(len(ts), dtype=bool)
    return np.asarray(ts >= f - pd.DateOffset(years=WINDOW))


def market_state(panel, bench: str, stocks: list) -> pd.DataFrame:
    """Date-level market inputs, each as its percentile within the trailing 5 years (point in time), in [-0.5, 0.5]."""
    close = panel.close
    s = close[bench]
    r = s.pct_change()
    Cs = close[stocks]
    raw = {"m_vol21": r.rolling(21).std(), "m_sma200": s / s.rolling(200).mean() - 1, "m_r63": s.pct_change(63),
           "m_breadth": (Cs > Cs.rolling(200, min_periods=200).mean()).where(Cs.notna()).mean(axis=1)}
    if "VIX" in close.columns and close["VIX"].notna().sum() > 500:
        raw["m_vix"] = close["VIX"].ffill()
        if "VIX3M" in close.columns and close["VIX3M"].notna().sum() > 500:
            raw["m_vix_term"] = close["VIX"].ffill() / close["VIX3M"].ffill()
    pr = lambda w: float((w <= w[-1]).mean()) - 0.5  # noqa: E731
    return pd.DataFrame({k: v.rolling(1260, min_periods=252).apply(pr, raw=True) for k, v in raw.items()})


def weights_for(dates: pd.Series | pd.DatetimeIndex, f: pd.Timestamp):
    if not HALFLIFE:
        return None
    age = (f - pd.DatetimeIndex(dates)).days.to_numpy() / 365.25
    return np.power(0.5, age / HALFLIFE)


def stock_study(panel, c, start, cash, spy, cost) -> dict:
    bench = c["benchmark"]
    non = set(c["non_stock_tickers"]) | {bench}
    stocks = [t for t in panel.close.columns if t not in non]
    C = panel.close[stocks]
    Rs = C.pct_change()
    adv = (C * panel.volume[stocks]).rolling(20, min_periods=15).mean()
    elig = panel.eligible.reindex(index=C.index, columns=stocks).fillna(False).astype(bool)
    univ = elig & (C >= 5) & (adv >= 20e6) & (C.rolling(252, min_periods=252).count() >= 252)
    raw = stock_features(panel, stocks, bench)
    F = {}
    for k in list(raw):                                               # rank one at a time to keep memory down
        F[k] = xs_rank(raw.pop(k).where(univ)).astype("float32")
    fwd = C.shift(-(H + 1)) / C.shift(-1) - 1                          # bought at close d+1, held a month
    tgt = xs_rank(fwd.where(univ))
    dates = C.index
    mdays = rebal_days(dates[dates >= dates[0] + pd.Timedelta(days=380)], "M")
    pos = {d: i for i, d in enumerate(dates)}
    rows = []
    for d in mdays:
        m = univ.loc[d]
        if m.sum() < 20:
            continue
        x = pd.DataFrame({k: v.loc[d][m] for k, v in F.items()})
        x["date"], x["ticker"], x["y"], x["fwd"] = d, x.index, tgt.loc[d][m], fwd.loc[d][m]
        x["end_i"] = pos[d] + H + 1
        rows.append(x)
    D = pd.concat(rows, ignore_index=True)
    fcols = list(F)
    D[fcols] = D[fcols].fillna(0.0)                                   # a missing rank sits in the middle
    if MARKET:
        M = market_state(panel, bench, stocks)
        mcols = list(M.columns)
        D = D.join(M, on="date")
        D[mcols] = D[mcols].fillna(0.0)
        inter = {f"{a}*{b}": D[a] * D[b] for a in fcols for b in mcols}
        D = pd.concat([D, pd.DataFrame(inter)], axis=1)
        fcols = fcols + mcols + list(inter)
    years = sorted({d.year for d in D["date"]})
    first_test = max(years[0] + MIN_TRAIN_YEARS, pd.Timestamp(start).year)
    models = make_models("reg")
    preds = {k: [] for k in (list(models) if models else ["ridge"])}
    coefs = None
    fps = fit_points(dates, first_test)
    for k, f in enumerate(fps):
        nxt = fps[k + 1] if k + 1 < len(fps) else dates[-1] + pd.Timedelta(days=1)
        tr = D[(D["end_i"] < pos[f]) & D["y"].notna() & in_window(D["date"], f)]
        te = D[(D["date"] >= f) & (D["date"] < nxt)]
        y = f.year
        if len(tr) < 1000 or te.empty:
            continue
        if models:
            for name, mk in models.items():
                mdl = mk().fit(tr[fcols].to_numpy(), tr["y"].to_numpy(), sample_weight=weights_for(tr["date"], f))
                preds[name].append(pd.Series(mdl.predict(te[fcols].to_numpy()), index=te.index))
                if name == "ridge":
                    top = sorted(zip(fcols, mdl.coef_), key=lambda z: -abs(z[1]))[:12]
                    coefs = {k_: _f(v, 4) for k_, v in top}
        else:
            w = ridge_np(tr[fcols].to_numpy(), tr["y"].to_numpy())
            preds["ridge"].append(pd.Series(np.c_[np.ones(len(te)), te[fcols].to_numpy()] @ w, index=te.index))
            coefs = dict(zip(fcols, [_f(v, 4) for v in w[1:]]))
        if RETRAIN != "monthly" or f.month == 12:
            log("stock models fit for", y, "train rows", len(tr))
    P = {k: pd.concat(v) for k, v in preds.items() if v}
    if not P:
        return {"first_test_year": int(first_test), "rows": int(len(D)), "features": fcols, "models": {},
                "skipped": "too few training rows"}
    if "ridge" in P and "gbm" in P:
        rk = lambda s: s.groupby(D.loc[s.index, "date"]).rank(pct=True)  # noqa: E731
        P["ensemble"] = (rk(P["ridge"]) + rk(P["gbm"])) / 2
    P["control_momentum_12_1"] = D.loc[pd.concat(list(P.values())).index.unique(), "r12_1"]
    out = {"first_test_year": int(first_test), "rows": int(len(D)), "features": fcols, "ridge_coefs_last_year": coefs,
           "models": {}}
    for name, p in P.items():
        dd = D.loc[p.index, ["date", "ticker", "fwd"]].assign(p=p.values)
        ics = dd.groupby("date").apply(lambda g: spearman(g["p"], g["fwd"]))
        ics = ics.dropna()
        ic_t = float(ics.mean() / (ics.std(ddof=1) / math.sqrt(len(ics)))) if len(ics) > 2 else float("nan")
        # top 20% long-only, and top-minus-bottom spread, rebalanced at each month end
        piv = dd.pivot_table(index="date", columns="ticker", values="p").reindex(columns=stocks)
        W = pd.DataFrame(np.nan, index=dates, columns=stocks)
        Wb = W.copy()
        for d, row in piv.iterrows():
            row = row.dropna()
            n = max(int(len(row) * TOP), 1)
            w = pd.Series(0.0, index=stocks)
            w[row.nlargest(n).index] = 1.0 / n
            W.loc[d] = w
            b = pd.Series(0.0, index=stocks)
            b[row.nsmallest(n).index] = 1.0 / n
            Wb.loc[d] = b
        first_d = piv.index.min()
        W = W.ffill().fillna(0.0)
        Wb = Wb.ffill().fillna(0.0)
        r_long, t_long = run_weights(W, Rs, cost)
        r_bot, _ = run_weights(Wb, Rs, cost)
        r_long, r_ls = r_long[r_long.index > first_d], (r_long - r_bot)[r_long.index > first_d]
        out["models"][name] = {
            "ic_mean": _f(ics.mean()), "ic_t": _f(ic_t, 2), "ic_hit": _f((ics > 0).mean(), 3), "months": int(len(ics)),
            "ic_oos_from_split": _f(ics[ics.index.year >= SPLIT_YEAR].mean()),
            "long_top20": stats_block(r_long, spy, cash), "turnover_per_year": _f(t_long, 1),
            "top_minus_bottom": stats_block(r_ls, spy, cash),
            "ic_by_year": {int(k): _f(v, 4) for k, v in ics.groupby(ics.index.year).mean().items()},
        }
        log("stock model scored", name)
    return out


# ------------------------------------------------------------------ part 2: SPY forecast
def spy_study(panel, c, start, cash, spy, cost) -> dict:
    bench = c["benchmark"]
    close = panel.close
    s = close[bench]
    r = s.pct_change()
    non = set(c["non_stock_tickers"]) | {bench}
    stocks = [t for t in close.columns if t not in non]
    Cs = close[stocks]
    have = lambda t: t in close.columns and close[t].notna().sum() > 500  # noqa: E731
    f = {"r5": s.pct_change(5), "r21": s.pct_change(21), "r63": s.pct_change(63), "r252": s.pct_change(252),
         "sma200": s / s.rolling(200).mean() - 1, "vol21": r.rolling(21).std() * math.sqrt(252),
         "vol_ratio": r.rolling(21).std() / r.rolling(252).std(),
         "breadth200": (Cs > Cs.rolling(200, min_periods=200).mean()).where(Cs.notna()).mean(axis=1),
         "breadth_mom": (Cs.shift(21) / Cs.shift(252) > 1).where(Cs.notna()).mean(axis=1),
         "dispersion": Cs.pct_change(21).std(axis=1)}
    used = []
    if have("VIX"):
        f["vix"] = close["VIX"]
        used.append("VIX")
        if have("VIX3M"):
            f["vix_term"] = close["VIX"] / close["VIX3M"]
            used.append("VIX3M")
    for t, nm in (("HYG", "credit"), ("TLT", "bonds"), ("GLD", "gold")):
        if have(t):
            f[f"{nm}_r21"] = close[t].pct_change(21)
            used.append(t)
    if have("HYG") and have("LQD"):
        f["hyg_lqd_r21"] = close["HYG"].pct_change(21) - close["LQD"].pct_change(21)
        used.append("LQD")
    X = pd.DataFrame(f)
    fwd = s.shift(-(H + 1)) / s.shift(-1) - 1
    cfwd = (1 + cash).cumprod()
    cfwd = cfwd.shift(-(H + 1)) / cfwd.shift(-1) - 1
    y = (fwd > cfwd).astype(float).where(fwd.notna())
    dates = s.index
    ok = X.notna().all(axis=1)
    first_ok = X.index[ok.to_numpy().argmax()] if ok.any() else dates[-1]
    years = sorted({d.year for d in dates if d >= first_ok})
    first_test = max(years[0] + MIN_TRAIN_YEARS, pd.Timestamp(start).year) if years else None
    models = make_models("clf")
    mdays = rebal_days(dates, "M")
    preds = {k: pd.Series(np.nan, index=dates) for k in (models or {})}
    if models and first_test:
        fps = fit_points(dates, first_test)
        dpos = {d: i for i, d in enumerate(dates)}
        for k, f in enumerate(fps):
            nxt = fps[k + 1] if k + 1 < len(fps) else dates[-1] + pd.Timedelta(days=1)
            yr, fi = f.year, dpos[f]
            tr_idx = dates[(np.arange(len(dates)) + H + 1 < fi) & ok.to_numpy() & y.notna().to_numpy() & in_window(dates, f)]
            te_idx = dates[(dates >= f) & (dates < nxt) & ok.to_numpy()]
            if len(tr_idx) < 500 or y.loc[tr_idx].nunique() < 2 or len(te_idx) == 0:
                continue
            mu, sd = X.loc[tr_idx].mean(), X.loc[tr_idx].std().replace(0, 1)
            Xt, Xe = ((X.loc[tr_idx] - mu) / sd).to_numpy(), ((X.loc[te_idx] - mu) / sd).to_numpy()
            for name, mk in models.items():
                mdl = mk().fit(Xt, y.loc[tr_idx].to_numpy(), sample_weight=weights_for(tr_idx, f))
                preds[name].loc[te_idx] = mdl.predict_proba(Xe)[:, 1]
            if RETRAIN != "monthly" or f.month == 12:
                log("spy models fit for", yr, "train days", len(tr_idx))
    out = {"inputs_used": used, "first_test_year": first_test, "models": {}}
    for name, p in preds.items():
        pm = p.loc[mdays].dropna()
        if pm.empty:
            continue
        ym = y.reindex(pm.index)
        mk = ym.notna()
        acc = float(((pm[mk] > 0.5) == (ym[mk] == 1)).mean())
        base = float(ym[mk].mean())
        hold = (pm > 0.5).astype(float).reindex(dates).ffill().fillna(np.nan)
        hold = hold[hold.index >= pm.index[0]].fillna(0.0)
        wl = hold.shift(LAG).fillna(0.0)
        turn = wl.diff().abs().fillna(wl.abs())
        strat = wl * spy.reindex(wl.index).fillna(0) + (1 - wl) * cash.reindex(wl.index).fillna(0) - turn * cost
        out["models"][name] = {
            "months": int(mk.sum()), "accuracy": _f(acc, 3), "base_rate_up": _f(base, 3),
            "accuracy_always_up": _f(max(base, 1 - base), 3), "auc": _f(auc(ym[mk].to_numpy(), pm[mk].to_numpy()), 3),
            "brier": _f(float(((pm[mk] - ym[mk]) ** 2).mean()), 4), "share_in_spy": _f(float((pm > 0.5).mean()), 3),
            "strategy": stats_block(strat.iloc[1:], spy, cash),
            "spy_same_period": stats_block(spy.reindex(strat.index).iloc[1:], spy, cash)["all"],
        }
        log("spy model scored", name)
    return out


def main() -> None:
    from abg.config import Settings
    from abg.stocks.config import build_config
    from abg.stocks.research import Lab
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
    from abg.tradebook.common.config import with_overrides

    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    t0 = time.time()
    np.random.seed(SEED)
    store = BarStore.from_settings(s)
    u = Universe.load(store)
    c = copy.deepcopy(build_config(s, u))
    c["non_stock_tickers"] = sorted(set(c.get("non_stock_tickers", [])) | set(u.non_stock()))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        panel = store.panel(u.core(), benchmark=c["benchmark"], start=PANEL_START,
                            min_bars=int(c.get("min_bars", 250)), warn=False)
    last = panel.dates[-1]
    c["start"] = str(max(last - pd.DateOffset(years=10), pd.Timestamp(c.get("start") or panel.dates[0]),
                         panel.dates[0] + pd.DateOffset(years=1)).date())
    close = panel.close
    rets = close.pct_change()
    spy = rets[c["benchmark"]]
    cash_sym = next((x for x in ("BIL", "SHY") if x in close.columns and close[x].notna().sum() > 500), None)
    cash = rets[cash_sym].fillna(0) if cash_sym else pd.Series(0.0, index=close.index)
    co = c.get("costs") or {}
    cost = (float(co.get("slippage_bps", 5.0)) + float(co.get("commission_bps", 1.0))) / 1e4
    try:
        import sklearn
        skv = sklearn.__version__
    except ImportError:
        skv = None
    R = {"panel_first_day": str(panel.dates[0].date()), "last_day": str(last.date()), "panel_names": len(panel.tickers),
         "backtest_start": c["start"], "retrain": RETRAIN, "window_years": WINDOW, "market_state": MARKET,
         "halflife_years": HALFLIFE, "cash_proxy": cash_sym or "not in data (0%)", "sklearn": skv or "not installed"}
    log("panel", R)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        R["stocks"] = stock_study(panel, c, panel.dates[0], cash, spy, cost)
        log("part 1", f"{time.time() - t0:.0f}s")
        R["spy"] = spy_study(panel, c, panel.dates[0], cash, spy, cost)
        log("part 2", f"{time.time() - t0:.0f}s")
        if skv and RETRAIN == "yearly" and not WINDOW and not MARKET and not HALFLIFE:
            lab = Lab(c, panel)
            base = lab.run()
            ml = lab.run(with_overrides(c, {"books.trend_pullback.ml.enabled": True}))
            R["desk_ml_filter"] = {"baseline": summary(base, panel), "ml_on": summary(ml, panel)}
            log("part 3", f"{time.time() - t0:.0f}s")
        else:
            R["desk_ml_filter"] = "not run" if skv else "not run: scikit-learn not installed"

    n = len(R["stocks"]["models"]) - 1 + len(R["spy"]["models"]) + (1 if isinstance(R["desk_ml_filter"], dict) else 0)
    prior = PRIOR if PRIOR is not None else 15 + (6 if (RETRAIN != "yearly" or WINDOW) else 0) + (5 if (RETRAIN != "yearly" and WINDOW) else 0)                                           # alpha_study: 10 candidates + 5 engine variants
    R["multiple_testing"] = {"this_study": n, "with_alpha_study": n + prior,
                             "t_needed_5pct_bonferroni": _f(NormalDist().inv_cdf(1 - 0.05 / (2 * (n + prior))), 2)}
    R["seconds"] = round(time.time() - t0)
    OUT.write_text(json.dumps(R, default=str, indent=1))
    log("wrote", OUT, "in", R["seconds"], "s")
    print_summary(R)


def print_summary(R: dict) -> None:
    def row(x):
        if not x:
            return "n/a"
        return f"{_pct(x.get('cagr'))} sh {x.get('sharpe')} dd {_pct(x.get('max_dd'))}" + \
               (f" b {x.get('beta')} a {_pct(x.get('alpha_ann'))} t {x.get('alpha_t')}" if "beta" in x else "")

    print("== data", json.dumps({k: R.get(k) for k in ("panel_first_day", "last_day", "panel_names", "cash_proxy", "sklearn",
                                                       "retrain", "window_years", "market_state", "halflife_years")}))
    st = R["stocks"]
    print("== 1 stock forecasts, first test year", st["first_test_year"], "rows", st["rows"])
    for k, v in st["models"].items():
        print(f"{k} | IC {v['ic_mean']} t {v['ic_t']} hit {v['ic_hit']} n {v['months']} IC>={SPLIT_YEAR} {v['ic_oos_from_split']} | "
              f"top20 all {row(v['long_top20']['all'])} | top20 {SPLIT_YEAR}+ {row(v['long_top20']['oos'])} | "
              f"top-bottom all {row(v['top_minus_bottom']['all'])} | {SPLIT_YEAR}+ {row(v['top_minus_bottom']['oos'])} | turn {v['turnover_per_year']}")
        print("   IC by year", json.dumps(v["ic_by_year"], separators=(",", ":")))
    print("   ridge coefs", json.dumps(st.get("ridge_coefs_last_year"), separators=(",", ":")))
    sp = R["spy"]
    print("== 2 SPY forecast, inputs", sp["inputs_used"], "first test year", sp["first_test_year"])
    for k, v in sp["models"].items():
        print(f"{k} | months {v['months']} acc {v['accuracy']} vs always-up {v['accuracy_always_up']} auc {v['auc']} "
              f"brier {v['brier']} in SPY {v['share_in_spy']} | strat all {row(v['strategy']['all'])} | "
              f"{SPLIT_YEAR}+ {row(v['strategy']['oos'])} | SPY same period {row(v['spy_same_period'])}")
        print("   years", json.dumps(v["strategy"]["years"], separators=(",", ":")))
    dm = R["desk_ml_filter"]
    if isinstance(dm, dict):
        for k, v in dm.items():
            print(f"== 3 desk {k} | all {row(v['all'])} | oos {row(v['oos'])} | swing {json.dumps(v['swing'])} | "
                  f"swing oos {json.dumps(v['swing_oos'])}")
    else:
        print("== 3", dm)
    print("== multiple testing", json.dumps(R["multiple_testing"]))


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--retrain" in a:
        RETRAIN = a[a.index("--retrain") + 1]
    if "--window" in a:
        WINDOW = int(a[a.index("--window") + 1])
    MARKET = "--market-state" in a
    if "--halflife" in a:
        HALFLIFE = float(a[a.index("--halflife") + 1])
    if "--panel-start" in a:
        PANEL_START = a[a.index("--panel-start") + 1]
    if "--prior" in a:
        PRIOR = int(a[a.index("--prior") + 1])
    if RETRAIN != "yearly" or WINDOW or MARKET or HALFLIFE:
        OUT = Path.home() / (f"ml_study_{RETRAIN}{'_w' + str(WINDOW) if WINDOW else ''}"
                             f"{'_ms' if MARKET else ''}{'_hl' + str(HALFLIFE) if HALFLIFE else ''}.json")
    if "--print" in a:
        print_summary(json.loads(OUT.read_text()))
    else:
        main()
