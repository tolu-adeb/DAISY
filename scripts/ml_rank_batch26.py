"""Batch 26 (docs/29, "Batch 26: machine-learning stock ranker on the clean pool"), server, protocol v3.2. Registered
before it runs; every setting below is fixed before any return is read (Toluwani Dec 5 2026, "could you start a thread
to start testing that?", after asking whether machine learning could help the testing).

What it is
  One cross-sectional model ranks every eligible clean-pool stock at each month end by its expected return over the
  next month, from many inputs at once instead of one rule at a time. docs/26 tried this on today's S&P names with
  price inputs only (survivorship-flattered; alpha t 2.99, faded after 2021). This run differs in three ways: the
  clean pool (companies only, delisting losses counted, small and dead names included), SEC filing events as inputs,
  and a long/short book that can sit in the kept mix.

Inputs (fixed; each ranked across stocks each month, missing = middle rank)
  price/volume  mom_12_1, mom_6_1, rev_1m, rev_1w, vol_60, beta_252 (vs SPY), max_21 (largest daily gain last month),
                log_dollar_volume (20-day median), dv_trend (20-day vs 252-day median dollar volume), high_252
                (close / 252-day high), amihud_21 (illiquidity), log_price
  SEC events    counts in the last 126 sessions, each filing usable from the first session after its filing date:
                nt_late (NT 10-K / NT 10-Q), unreg_sale (8-K 3.02), takedown (424B5), distress_8k (8-K 4.01, 4.02,
                3.01), officer_change (8-K 5.02), any_8k (all 8-Ks)
  Value and quality inputs are "not in data" for the clean pool (the EDGAR facts store covers S&P core names only).
Target  cross-sectional rank of the next holding month's return (delisting bars included).
Models (no tuning, settings fixed here)
  ridge  sklearn Ridge(alpha=10) on centred ranks
  gbm    sklearn HistGradientBoostingRegressor(learning_rate 0.05, max_iter 300, max_leaf_nodes 15,
         min_samples_leaf 500, l2 1.0, no early stopping, random_state 0)
  ens    average of the two models' cross-sectional ranks
Walk-forward  refit once a year on every earlier month whose target month had fully ended before the first decision
              of the test year (expanding window, purged); score that year; never a fit on the year it scores.
              First decisions need 252 sessions of history (2017-01); hold years 2018 to 2025-06. The final refit
              on all data is never made, because it is never evidence (protocol v3).
Books (each model x two books = 6 trials)
  <m>_ls    long the top decile, short the bottom decile, equal weight, 100% each side (200% gross, dollar neutral),
            capital in T-bills; costs 10 bps a side on traded weight at each monthly rebalance; borrow 3% a year on
            the short side; 1.5% a year spread drag on gross as batch 22.
  <m>_long  long the top decile only, 100% invested, no hedge (to read against SPY's return); same costs.
  Weights are held constant through the month (the same daily-constant-weight approximation as batch 22's books).
Blend (1 trial)  blend_v26 = blend_v24's parts (SPY, tlt_month_end, rebal_flow_ls, late_filer20_short,
                 dilution20_short) + ens_ls, rule B22.SPEC["blend"]. blend_v24 recomputed on the same days is
                 printed beside it as a reference (not a trial; batch 24's own book).
Report only (not trials)  monthly information coefficient (rank correlation of forecast and outcome) by model and by
  year; each input's own IC; mean ridge coefficients; this year / last year / 5y Sharpe; every-regime test; cost
  stress 1x/2x/3x; a monthly equity curve for the chart.
Gates  as batch 25: B19.score tiers on recent walk-forward Sharpe (2020 on), alpha t vs SPY at the unrounded ledger bar
  and deflated Sharpe >= 0.95 for "passes". Window: clean pool, data before 2025-07-01 (holdout sealed), scored from
  2016-07-01 (in practice from the first out-of-sample month, 2018-01). Trials 7 (209 -> 216). Ledger row through
  run_guard. It runs before batch 25 (ledger 209; order swapped Dec 5 at Toluwani's request to see it before the presentation).

  cd ~/abg-next && .venv/bin/python -c "import sklearn; print(sklearn.__version__)"
  cd ~/abg-next && .venv/bin/python scripts/ml_rank_batch26.py fingerprint | run
Writes <data>/research/books/batch26.json and batch26_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import time
import warnings
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
from etf_books_batch import blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
PRICE_FEATURES = ["mom_12_1", "mom_6_1", "rev_1m", "rev_1w", "vol_60", "beta_252", "max_21", "log_dollar_volume",
                  "dv_trend", "high_252", "amihud_21", "log_price"]
EVENT_FEATURES = {"nt_late": {"index": ["NT 10-K", "NT 10-Q"]}, "unreg_sale": {"items": ["3.02"]},
                  "takedown": {"index424": ["424B5"]}, "distress_8k": {"items": ["4.01", "4.02", "3.01"]},
                  "officer_change": {"items": ["5.02"]}, "any_8k": {"items": ["*"]}}
SPEC = {
    "batch": "batch26", "protocol": "v3.2", "base": "batch24 (417f39f6dbe86ff7)", "pool": "research/wide_clean",
    "holdout_from": "2025-07-01", "score_from": "2016-07-01",
    "features": {"price": PRICE_FEATURES, "events": EVENT_FEATURES, "event_window_sessions": 126, "history_sessions": 252,
                 "transform": "cross-sectional percentile rank, missing = 0.5, centred"},
    "eligible": {"min_price": 5.0, "min_dollar_volume": 1e6, "dv_window": 20},
    "target": "cross-sectional rank of next holding-month return",
    "rebalance": "last session of each month",
    "models": {"ridge": {"alpha": 10.0},
               "gbm": {"learning_rate": 0.05, "max_iter": 300, "max_leaf_nodes": 15, "min_samples_leaf": 500,
                       "l2_regularization": 1.0, "early_stopping": False, "random_state": 0},
               "ens": "mean of ridge and gbm cross-sectional ranks"},
    "walk_forward": {"refit": "yearly", "window": "expanding", "purge": "target month ended before the test year's first decision",
                     "first_hold_year": 2018},
    "books": {"ls": {"top": 0.1, "bottom": 0.1, "long_gross": 1.0, "short_gross": 1.0},
              "long": {"top": 0.1, "long_gross": 1.0}},
    "costs": {"bps_side": 10.0, "borrow_pa_short": 0.03, "spread_pa": 0.015},
    "blends": {"blend_v26": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "dilution20_short", "ens_ls"]},
    "reference_blends": {"blend_v24_same_days": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "dilution20_short"]},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 209, "this_batch": 7, "alpha": 0.05},
}
TRIAL_BOOKS = [f"{m}_{b}" for m in ("ridge", "gbm", "ens") for b in ("ls", "long")] + ["blend_v26"]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 26 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- inputs

def price_features(C: pd.DataFrame, V: pd.DataFrame, spy: pd.Series, at: pd.DatetimeIndex) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Each input computed on the daily panel, then kept only on the decision rows ``at`` (keeps memory small)."""
    R = C.pct_change(fill_method=None)
    s = spy.reindex(C.index).pct_change(fill_method=None)
    dvd = C * V
    dv20 = dvd.rolling(20, min_periods=20).median()
    pos = lambda x: x.where(x > 0)  # noqa: E731
    f = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        f["mom_12_1"] = (C.shift(21) / C.shift(252) - 1).loc[at]
        f["mom_6_1"] = (C.shift(21) / C.shift(126) - 1).loc[at]
        f["rev_1m"] = (C / C.shift(21) - 1).loc[at]
        f["rev_1w"] = (C / C.shift(5) - 1).loc[at]
        f["vol_60"] = R.rolling(60, min_periods=50).std().loc[at]
        mR = R.rolling(252, min_periods=200).mean()
        ms = s.rolling(252, min_periods=200).mean()
        cov = R.mul(s, axis=0).rolling(252, min_periods=200).mean() - mR.mul(ms, axis=0)
        del mR
        var = (s * s).rolling(252, min_periods=200).mean() - ms * ms
        f["beta_252"] = cov.loc[at].div(var.loc[at], axis=0)
        del cov
        f["max_21"] = R.rolling(21, min_periods=15).max().loc[at]
        f["log_dollar_volume"] = np.log(pos(dv20.loc[at]))
        f["dv_trend"] = np.log(pos(dv20.loc[at]) / pos(dvd.rolling(252, min_periods=200).median().loc[at]))
        f["high_252"] = (C / C.rolling(252, min_periods=200).max()).loc[at]
        f["amihud_21"] = (R.abs() / pos(dvd)).rolling(21, min_periods=15).mean().loc[at]
        f["log_price"] = np.log(pos(C.loc[at]))
    return f, dv20.loc[at]


def event_rows(data: Path, sic: dict, kept: set) -> tuple[pd.DataFrame, dict]:
    """(symbol, date, feature) for every SEC event input, from the caches batches 22 to 24 built."""
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    rows, rep = [], {}
    for name, src, forms in (("index", "sec_index", None), ("index424", "sec_index_424", None)):
        files = sorted((data / "research" / src).glob("form_*.csv"))
        rep[f"{src}_files"] = len(files)
        if not files:
            continue
        df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
        df["symbol"] = df["cik"].map(sym_of)
        df = df[df["symbol"].notna()]
        for feat, spec in EVENT_FEATURES.items():
            if name in spec:
                e = df[df["form"].isin(spec[name])]
                rows += [{"symbol": a, "date": b, "feature": feat} for a, b in zip(e["symbol"], e["date"])]
    k8 = sorted((data / "research" / "sec_8k" / "cik").glob("*.json"))
    rep["sec_8k_companies"] = len(k8)
    for f in k8:
        sym = sym_of.get(int(f.stem))
        if sym is None:
            continue
        for r in json.loads(f.read_text()):
            items = {x.strip() for x in str(r.get("items", "")).split(",")}
            for feat, spec in EVENT_FEATURES.items():
                codes = spec.get("items")
                if codes and ("*" in codes or items & set(codes)):
                    rows.append({"symbol": sym, "date": r["date"], "feature": feat})
    ev = pd.DataFrame(rows, columns=["symbol", "date", "feature"])
    ev["date"] = pd.to_datetime(ev["date"])
    ev = ev.drop_duplicates()
    rep["events"] = {k: int(v) for k, v in ev["feature"].value_counts().items()}
    return ev, rep


def event_features(ev: pd.DataFrame, idx: pd.DatetimeIndex, cols: pd.Index, at: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    """Counts over the last 126 sessions up to each decision row; a filing counts from the first session after its date."""
    w = SPEC["features"]["event_window_sessions"]
    ai = idx.get_indexer(at)
    out = {}
    for feat in EVENT_FEATURES:
        e = ev[(ev["feature"] == feat) & ev["symbol"].isin(cols)]
        M = np.zeros((len(idx) + 1, len(cols)))
        if len(e):
            k = idx.searchsorted(e["date"].to_numpy(), side="right")
            ok = k < len(idx)
            np.add.at(M, (k[ok] + 1, cols.get_indexer(e["symbol"].to_numpy()[ok])), 1.0)
        cum = M.cumsum(axis=0)                                     # cum[i + 1] = events placed on sessions 0..i
        out[feat] = pd.DataFrame(cum[ai + 1] - cum[np.maximum(ai + 1 - w, 0)], index=at, columns=cols)
    return out


def xs_rank(row: pd.Series) -> pd.Series:
    return row.rank(pct=True).fillna(0.5) - 0.5


# ---------------------------------------------------------------- panel and walk-forward

def build_panel(C, V, spy, ev) -> tuple[pd.DataFrame, list[pd.Timestamp], dict]:
    idx = C.index
    me = pd.Series(idx, index=idx).groupby([idx.year, idx.month]).max().to_list()
    hist = SPEC["features"]["history_sessions"]
    dec = [d for d in me if idx.get_loc(d) >= hist and d < idx[-1]]
    at = pd.DatetimeIndex(dec + [idx[-1]])
    feats, dv20 = price_features(C, V, spy, at)
    feats.update(event_features(ev, idx, C.columns, at))
    R = C.pct_change(fill_method=None)
    G = (1 + R.fillna(0.0)).cumprod().loc[at]
    del R
    Cat = C.loc[at]
    el = SPEC["eligible"]
    parts, n_el = [], {}
    names = PRICE_FEATURES + list(EVENT_FEATURES)
    for i, d in enumerate(dec):
        nxt = at[i + 1]
        c = Cat.loc[d]
        ok = c.notna() & (c >= el["min_price"]) & (dv20.loc[d] >= el["min_dollar_volume"]) & feats["mom_12_1"].loc[d].notna()
        syms = ok.index[ok]
        n_el[str(d.date())] = int(len(syms))
        if len(syms) < 50:
            continue
        X = pd.DataFrame({k: xs_rank(feats[k].loc[d, syms]) for k in names})
        fwd = G.loc[nxt, syms] / G.loc[d, syms] - 1
        X["fwd"] = fwd
        X["y"] = fwd.rank(pct=True) - 0.5
        X["date"] = d
        X["next"] = nxt
        X["symbol"] = syms
        parts.append(X.reset_index(drop=True))
    P = pd.concat(parts, ignore_index=True)
    return P, dec, {"decisions": len(dec), "first_decision": str(dec[0].date()), "eligible_median": float(np.median(list(n_el.values()))),
                    "eligible_by_decision": n_el}


def walk_forward(P: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    names = PRICE_FEATURES + list(EVENT_FEATURES)
    P = P.copy()
    P["hold_year"] = (P["date"] + pd.Timedelta(days=5)).dt.year   # a month-end decision is held through the next month
    first = SPEC["walk_forward"]["first_hold_year"]
    P["ridge"] = np.nan
    P["gbm"] = np.nan
    coefs, fits = {}, {}
    for Y in sorted(y for y in P["hold_year"].unique() if y >= first):
        test = P["hold_year"] == Y
        t0 = P.loc[test, "date"].min()
        train = P["next"] <= t0                                    # target fully known at the test year's first decision
        Xtr, ytr = P.loc[train, names].to_numpy(), P.loc[train, "y"].to_numpy()
        r = Ridge(alpha=SPEC["models"]["ridge"]["alpha"]).fit(Xtr, ytr)
        g = HistGradientBoostingRegressor(**SPEC["models"]["gbm"]).fit(Xtr, ytr)
        Xte = P.loc[test, names].to_numpy()
        P.loc[test, "ridge"] = r.predict(Xte)
        P.loc[test, "gbm"] = g.predict(Xte)
        coefs[int(Y)] = {k: float(v) for k, v in zip(names, r.coef_)}
        fits[int(Y)] = {"train_rows": int(train.sum()), "train_from": str(P.loc[train, "date"].min().date()),
                        "train_to": str(P.loc[train, "date"].max().date()), "test_rows": int(test.sum())}
    P = P[P["ridge"].notna()].copy()
    for m in ("ridge", "gbm"):
        P[m + "_r"] = P.groupby("date")[m].rank(pct=True)
    P["ens"] = (P["ridge_r"] + P["gbm_r"]) / 2
    return P, {"fits": fits, "ridge_coef_mean": {k: float(np.mean([c[k] for c in coefs.values()])) for k in names}}


def ic_report(P: pd.DataFrame) -> dict:
    out = {}
    names = PRICE_FEATURES + list(EVENT_FEATURES)
    for m in ("ridge", "gbm", "ens") + tuple(names):
        ic = P.groupby("date").apply(lambda g: g[m].rank().corr(g["fwd"].rank()), include_groups=False).dropna()
        yr = ic.groupby(ic.index.year).mean()
        out[m] = {"ic_mean": float(ic.mean()), "ic_t": float(ic.mean() / ic.std() * math.sqrt(len(ic))) if ic.std() > 0 else None,
                  "months": int(len(ic)), "ic_2020_on": float(ic[ic.index >= "2020-01-01"].mean()),
                  "by_year": {int(k): round(float(v), 4) for k, v in yr.items()}}
    return out


def books_from(P: pd.DataFrame, R: pd.DataFrame, rf: pd.Series, model: str, kind: str) -> tuple[pd.Series, pd.Series, dict]:
    """Daily net returns, and the same with zero costs (for the cost stress)."""
    idx = R.index
    b, cst = SPEC["books"][kind], SPEC["costs"]
    net = pd.Series(np.nan, index=idx)
    gross0 = pd.Series(np.nan, index=idx)
    prev: dict[str, float] = {}
    turn, n_long, n_short = [], [], []
    for d, g in P.groupby("date", sort=True):
        nxt = g["next"].iloc[0]
        s = g.set_index("symbol")[model].rank(pct=True)
        top = s[s > 1 - b["top"]].index
        w = {x: b["long_gross"] / len(top) for x in top}
        if kind == "ls":
            bot = s[s <= b["bottom"]].index
            for x in bot:
                w[x] = w.get(x, 0.0) - b["short_gross"] / len(bot)
            n_short.append(len(bot))
        n_long.append(len(top))
        tr = sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
        turn.append(tr)
        prev = w
        i0, i1 = idx.get_loc(d) + 1, idx.get_loc(nxt) + 1
        days = idx[i0:i1]
        if len(days) == 0:
            continue
        cols = list(w)
        wv = np.array([w[k] for k in cols])
        Rm = R.loc[days, cols].fillna(0.0).to_numpy()
        port = Rm @ wv
        f = rf.reindex(days).fillna(0.0).to_numpy()
        lg = wv[wv > 0].sum()
        sg = -wv[wv < 0].sum()
        if kind == "ls":
            base = f + port - (lg - sg) * f                       # capital in T-bills, long and short legs earn over cash
        else:
            base = port + (1 - lg) * f
        drag = sg * cst["borrow_pa_short"] / 252 + (lg + sg) * cst["spread_pa"] / 252
        r = base - drag
        r0 = base.copy()
        r[0] -= tr * cst["bps_side"] / 1e4
        net.loc[days] = r
        gross0.loc[days] = r0
    info = {"rebalances": len(turn), "avg_turnover_per_rebalance": float(np.mean(turn)) if turn else None,
            "avg_names_long": float(np.mean(n_long)) if n_long else None, "avg_names_short": float(np.mean(n_short)) if n_short else None}
    return net.dropna(), gross0.dropna(), info


def window_sharpes(r: pd.Series, rf: pd.Series) -> dict:
    ex = (r - rf.reindex(r.index).fillna(0.0)).dropna()
    end = ex.index[-1]

    def sh(x):
        return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 60 and x.std() > 0 else "not in data"
    first = ex.index[0]
    return {"this_year_" + str(end.year): sh(ex[ex.index.year == end.year]), "last_year_" + str(end.year - 1): sh(ex[ex.index.year == end.year - 1]),
            "5y": sh(ex[ex.index > end - pd.DateOffset(years=5)]) if first <= end - pd.DateOffset(years=5) else "not in data",
            "10y": sh(ex[ex.index > end - pd.DateOffset(years=10)]) if first <= end - pd.DateOffset(years=10) else "not in data"}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/ml_rank_batch26.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    import sklearn
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 26 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch26", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: run batch 25 first, or register again")
    folder = data / "research" / "books"
    res_file = folder / "batch26.json"
    if res_file.exists():
        sys.exit("batch 26 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    need = {"late_filer20_short": folder / "batch22_late_filer20_short.csv", "dilution20_short": folder / "batch24_dilution20_short.csv",
            **{k: folder / f for k, f in B22.SPEC["prior_files"].items()}}
    missing = [str(p) for p in need.values() if not p.exists()]
    k8 = data / "research" / "sec_8k" / "cik"
    if missing or not k8.exists():
        sys.exit(f"needs batches 22 to 24 first; missing: {missing or 'sec_8k/cik'}")
    inputs = ([clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", data / "research" / "dtb3.csv"]
              + list(need.values()) + sorted((data / "research" / "sec_index").glob("form_*.csv"))
              + sorted((data / "research" / "sec_index_424").glob("form_*.csv")) + sorted(k8.glob("*.json")))
    prov = RG.provenance(Path(__file__), inputs, base=data)
    prov["sklearn"] = sklearn.__version__
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    t0 = time.time()
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut].reindex_like(C[C.index < cut])
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    C, V = C[[c for c in C.columns if c in kept]], V[[c for c in V.columns if c in kept]]
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    ev, ev_rep = event_rows(data, sic, kept)
    print(json.dumps({"step": "events", "seconds": round(time.time() - t0), **ev_rep}), flush=True)
    P, dec, pan = build_panel(C, V, spy, ev)
    print(json.dumps({"step": "panel", "rows": int(len(P)), "decisions": pan["decisions"], "eligible_median": pan["eligible_median"],
                      "seconds": round(time.time() - t0)}), flush=True)
    P, wf = walk_forward(P)
    print(json.dumps({"step": "walk_forward", "fits": wf["fits"], "seconds": round(time.time() - t0)}), flush=True)
    ic = ic_report(P)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info = {}, {}, {}
    R = C.pct_change(fill_method=None)
    for m in ("ridge", "gbm", "ens"):
        for kind in ("ls", "long"):
            k = f"{m}_{kind}"
            books[k], books0[k], info[k] = books_from(P, R, rf, m, kind)
    prior = {k: pd.read_csv(p, index_col=0, parse_dates=True)["ret"] for k, p in need.items()}
    pool = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in prior.items()}, "ens_ls": books["ens_ls"].reindex(idx)})
    ml_start = books["ens_ls"].index[0]
    for name, cols in {**SPEC["blends"], **SPEC["reference_blends"]}.items():
        Pq = pool.loc[pool.index >= ml_start, cols]
        Pq = Pq[Pq.notna().all(axis=1).cumsum() > 0]
        books[name] = blend(Pq, rf.reindex(Pq.index).fillna(0.0), B22.SPEC["blend"])["ret"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "panel": pan, "walk_forward": wf, "ic": ic, "info": info, "results": {}, "regimes": {}, "windows": {}}
    spy_s = spy_ret[spy_ret.index >= ml_start].dropna()
    res["windows"]["SPY"] = window_sharpes(spy_s, rf)
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "corr_spy": d.get("corr_spy"), "dsr": q.get("dsr")})
        if k in books0:
            sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["tier_v32"] = ("passes" if base and sig and rs >= 1.2 else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["trial"] = k in TRIAL_BOOKS
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        res["windows"][k] = window_sharpes(r, rf)
    curve_keys = ["ens_ls", "ens_long", "blend_v26", "blend_v24_same_days"]
    me = pd.Series(idx, index=idx).groupby([idx.year, idx.month]).max().to_list()
    curve = {}
    for k in curve_keys:
        eq = (1 + books[k].dropna()).cumprod()
        curve[k] = {str(d.date()): round(float(eq.asof(d)), 4) for d in me if d >= eq.index[0]}
    eqs = (1 + spy_s).cumprod()
    curve["SPY"] = {str(d.date()): round(float(eqs.asof(d)), 4) for d in me if d >= eqs.index[0]}
    res["curve"] = curve
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch26_{k}.csv", header=True)
    row = RG.record(name="batch26", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 26: machine-learning stock ranker on the clean pool")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")} | {"seconds": round(time.time() - t0)}))
    print("IC " + json.dumps({k: {x: (round(v[x], 4) if isinstance(v[x], float) else v[x]) for x in ("ic_mean", "ic_t", "ic_2020_on", "months")}
                              for k, v in ic.items()}))
    print("IC_YEARS " + json.dumps({k: ic[k]["by_year"] for k in ("ridge", "gbm", "ens")}))
    print("RIDGE_COEF " + json.dumps({k: round(v, 4) for k, v in wf["ridge_coef_mean"].items()}))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "full_wf_sharpe",
            "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "corr_spy", "dsr", "checks", "v32_significant",
            "tier_v32", "trial", "cost_text", "years_ret")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("WINDOWS " + json.dumps(res["windows"], default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("CURVE_YEAR_END " + json.dumps({k: {d: v for d, v in c.items() if d[5:7] == "12" or d == max(c)} for k, c in curve.items()}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
