"""Batch 16 (docs/29, "Batch 16: low-correlation books, overfit checks, context layer"), laptop route. Registered first.
First batch under the new protocol (search to 2023-12-31, 2020-23 counted double, Monte Carlo gate, exam 2024-now later).

Toluwani (Dec 4 9:18 AM ET): look for non-correlated markers that will hold up, reduce overfitting, and let an ML layer use
context to direct the books. So every book here is an economically motivated idea with decades of published evidence,
a fixed textbook rule, no tuned parameters, and a low expected correlation with SPY:
  ff_prof_inv   profitability + investment factors (RMW, CMA; Fama-French 2015), half each, daily from French's library,
                less 2%/yr for trading a long-short stock version. PAPER FACTOR: the fund would need a stock L/S book to own it
  ff_umd        momentum factor (UMD; Jegadeesh-Titman 1993, Carhart 1997), less 3%/yr (higher turnover). Paper factor
  ff_hml        value factor (HML; Fama-French 1993), less 2%/yr. Paper factor
  gold_tsmom    GLD held when its 12-month return skipping the last month beats T-bills, else T-bills (Moskowitz-Ooi-Pedersen
                2012 time-series momentum); monthly
  curve_term    IEF held when the 10y-2y Treasury slope (FRED DGS10-DGS2) is above its trailing 5-year median, else
                T-bills (a steep curve carries a higher term premium; Fama-Bliss 1987, Campbell-Shiller 1991); monthly
Regime test (scripts/laptop_regimes.py, Toluwani's "keeps going no matter what"): a candidate must be robust: positive
in at least 75% of 14 fixed market windows (7 stress, 7 calm), 60% of the stress ones, and |down-market beta| <= 0.3.
Overfit checks (reported; part of the candidate rule): parameter neighbourhood for the two tunable books (gold look-back 6
/9/12 months; curve median window 3/5/7 years): a book is a candidate only if the MEDIAN of its neighbourhood clears the
candidate Sharpe, not just the registered value. Deflated Sharpe (Bailey and Lopez de Prado 2014) with the full trial
count is reported for every result. Neighbourhood variants are counted as trials.
Mixes (inverse vol, batch 3's rule with the flat-book fix; 10% and 15% risk levels; 1.5%/yr on gross above 1x):
  mix16_all       the five books
  mix16_ctx       the same five, directed by a small context layer: at each month end, for each book, a ridge regression
                  (lambda 1 on standardized inputs, 4 inputs, expanding window, at least 60 months, trained only on months
                  whose outcome was known by then) of next-month book excess return on: VIX vs its 1-year median, SPY vs
                  its 200-day average, 3-month change in T-bill rate, 10y-2y slope. Weight multiplier 1 + 0.5*tanh(z) of the
                  prediction (z vs its own past spread), so a book's weight moves between 0.5x and 1.5x, then the mix is
                  rescaled to its risk level. Four inputs and two fixed constants: kept small on purpose.
Trials: 5 books + 4 neighbourhood variants + 4 mixes = 13 (151 -> 164).
Bars (docs/29 new protocol): candidate weighted Sharpe 0.4, both halves positive, t 2; pass weighted Sharpe 1.2, halves
0.8, worst drop -15%, t at the ledger bar, Monte Carlo gate (median 5y Sharpe >= 1.0, P(5y loss) <= 5%). Annual return
vs SPY reported everywhere. Data on or after 2024-01-01 are cut before anything is built.

  python scripts/laptop_batch16.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch16.json and batch16_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import period_end, yearly  # noqa: E402
from flow_batch5 import held_book  # noqa: E402
import laptop_batch14 as B14  # noqa: E402
import laptop_data as LD  # noqa: E402
from laptop_regimes import RULE as REGIME_RULE, STRESS, CALM, regime_score  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch16", "protocol": "new (search to 2023-12-31, 2020-23 x2, MC gate, exam 2024-now)",
    "search_end": "2023-12-31", "recent_from": "2020-01-01", "recent_weight": 2.0,
    "factors": {"ff_prof_inv": {"legs": {"RMW": 0.5, "CMA": 0.5}, "cost_pa": 0.02},
                "ff_umd": {"legs": {"Mom": 1.0}, "cost_pa": 0.03},
                "ff_hml": {"legs": {"HML": 1.0}, "cost_pa": 0.02}},
    "gold_tsmom": {"asset": "GLD", "look_months": 12, "skip_months": 1, "neighbours": [6, 9]},
    "curve_term": {"asset": "IEF", "median_years": 5, "neighbours": [3, 7]},
    "bps": {"GLD": 3.0, "IEF": 2.0}, "borrow_pa": 0.005,
    "mixes": {"mix16_all": {"context": False}, "mix16_ctx": {"context": True}},
    "risk_levels": B14.SPEC["risk_levels"], "blend": {**B14.SPEC["blend"], "min_books": 3},
    "context": {"inputs": ["vix_rel", "spy_trend", "tbill_chg_3m", "slope_10y2y"], "ridge_lambda": 1.0, "min_months": 60,
                "tilt": 0.5},
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0, "regime_robust": True},
    "regimes": {"rule": REGIME_RULE, "stress": STRESS, "calm": CALM},
    "pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15, "mc_median_sharpe_5y": 1.0, "mc_p_loss_5y": 0.05},
    "keeper": {"sharpe": 1.0}, "close_to_goal": {"sharpe": 0.8, "t": 2.0},
    "montecarlo": {"paths": 5000, "block": 21, "days": 1260, "seed": 20261216},
    "ledger": {"before": 151, "this_batch": 13, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 16 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def trials() -> int:
    return SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]


def ledger_bar() -> float:
    return round(NormalDist().inv_cdf(1 - SPEC["ledger"]["alpha"] / (2 * trials())), 2)


# ---------------------------------------------------------------- books

def monthly_hold(ret: pd.Series, on: pd.Series, rf: pd.Series, bps: float) -> pd.Series:
    """Hold the asset in month m+1 when ``on`` (decided at month m's last close, data to that close) is True."""
    idx = ret.index
    pe = period_end(idx, "month")
    sig = pd.Series(np.nan, index=idx)
    sig[pe] = on.reindex(idx)[pe].astype(float)
    w = sig.ffill().shift(1)                                   # decided at the close, earns from the next session
    live = w.notna() & ret.notna()
    out = held_book(ret.to_frame("A"), w.fillna(0.0).to_frame("A"), rf, {"A": bps}, SPEC["borrow_pa"])
    return out.where(live.cumsum() > 0)


def gold_book(gld: pd.Series, rf: pd.Series, look: int) -> pd.Series:
    g = SPEC["gold_tsmom"]
    m = gld.resample("ME").last()
    mom = m.shift(g["skip_months"]) / m.shift(look) - 1
    bills = (1 + rf).cumprod().resample("ME").last()
    bmom = bills.shift(g["skip_months"]) / bills.shift(look) - 1
    on = (mom > bmom).where(mom.notna())
    on.index = [gld.index[gld.index <= d][-1] if (gld.index <= d).any() else d for d in on.index]
    return monthly_hold(gld.pct_change(fill_method=None), on.dropna().astype(bool), rf, SPEC["bps"]["GLD"])


def curve_book(ief: pd.Series, slope: pd.Series, rf: pd.Series, years: int) -> pd.Series:
    s = slope.reindex(ief.index).ffill()
    med = s.rolling(252 * years, min_periods=int(252 * years * 0.9)).median()
    on = (s > med).where(med.notna())
    return monthly_hold(ief.pct_change(fill_method=None), on.dropna().astype(bool), rf, SPEC["bps"]["IEF"])


def factor_books(ff: pd.DataFrame, idx: pd.DatetimeIndex, rf: pd.Series) -> dict[str, pd.Series]:
    out = {}
    for k, b in SPEC["factors"].items():
        ls = sum(w * ff[c] for c, w in b["legs"].items()) - b["cost_pa"] / 252
        out[k] = (rf.reindex(ls.index).fillna(0.0) + ls).reindex(idx)        # funded long-short: T-bills + spread
    return out


# ---------------------------------------------------------------- context layer

def context_inputs(close: pd.DataFrame, tb: pd.Series, slope: pd.Series) -> pd.DataFrame:
    idx = close.index
    vix = close["^VIX"]
    t = tb.reindex(idx).ffill()
    return pd.DataFrame({"vix_rel": vix / vix.rolling(252, min_periods=200).median() - 1,
                         "spy_trend": close["SPY"] / close["SPY"].rolling(200, min_periods=180).mean() - 1,
                         "tbill_chg_3m": t - t.shift(63), "slope_10y2y": slope.reindex(idx).ffill()}, index=idx)


def context_mult(books: pd.DataFrame, X: pd.DataFrame, rf: pd.Series) -> pd.DataFrame:
    """Month-end weight multipliers per book from an expanding-window ridge fit, using only finished months."""
    c = SPEC["context"]
    pe = np.flatnonzero(period_end(books.index, "month"))
    me = books.index[pe]
    ex = books.sub(rf.reindex(books.index).fillna(0.0), axis=0)
    nxt = pd.DataFrame({k: [ex[k].iloc[pe[j] + 1:pe[j + 1] + 1].sum(min_count=15) if j + 1 < len(pe) else np.nan
                            for j in range(len(pe))] for k in books.columns}, index=me)
    Xm = X.reindex(me)
    mult = pd.DataFrame(1.0, index=me, columns=books.columns)
    past_pred = {k: [] for k in books.columns}
    for j in range(len(me)):
        x_now = Xm.iloc[j]
        if x_now.isna().any():
            continue
        for k in books.columns:
            tr = pd.concat([Xm.iloc[:j], nxt[k].iloc[:j].rename("y")], axis=1).iloc[:-1].dropna()   # last one not finished
            if len(tr) < c["min_months"]:
                continue
            mu, sd = tr[c["inputs"]].mean(), tr[c["inputs"]].std().replace(0, 1.0)
            Z = ((tr[c["inputs"]] - mu) / sd).to_numpy()
            y = tr["y"].to_numpy() - tr["y"].mean()
            beta = np.linalg.solve(Z.T @ Z + c["ridge_lambda"] * np.eye(Z.shape[1]), Z.T @ y)
            p = float(((x_now[c["inputs"]] - mu) / sd).to_numpy() @ beta)
            hist = past_pred[k]
            s = np.std(hist) if len(hist) >= 12 else None
            hist.append(p)
            if s:
                mult.iloc[j, mult.columns.get_loc(k)] = 1 + c["tilt"] * math.tanh(p / s)
    return mult


def ctx_mix(books: pd.DataFrame, rf: pd.Series, mult: pd.DataFrame, tv: float, gc: float) -> pd.DataFrame:
    """B14.mix, with each book's month-end inverse-vol weight multiplied by its context multiplier before rescaling."""
    from etf_books_batch import drift_book
    b = SPEC["blend"]
    ex = books.sub(rf.reindex(books.index).fillna(0.0), axis=0)
    tgt = pd.DataFrame(np.nan, index=books.index, columns=books.columns)
    win = b["vol_window"]
    for i in np.flatnonzero(period_end(books.index, "month")):
        x = ex.iloc[max(0, i - win + 1):i + 1]
        x = x.loc[:, x.notna().sum() >= win * 0.95].dropna()
        x = x.loc[:, x.std() > 0]
        if x.shape[1] < b["min_books"] or len(x) < win * 0.9:
            continue
        v = x.std() * math.sqrt(252)
        w = (1 / v) / (1 / v).sum()
        d = books.index[i]
        if d in mult.index:
            w = w * mult.loc[d, w.index]
        e = math.sqrt(float(w @ (x.cov() * 252) @ w))
        w = w * tv / e
        w = w * min(1.0, gc / w.abs().sum())
        tgt.iloc[i] = w.reindex(books.columns).fillna(0.0).to_numpy()
    return drift_book(books, tgt, rf, {c: b["rebalance_bps"] for c in books.columns}, {"default": 0.0}, b["spread_pa"], lag=1)


# ---------------------------------------------------------------- statistics

def evaluate(r: pd.Series, rf: pd.Series, spy: pd.Series) -> dict:
    r = r.dropna()
    if len(r) < 252 * 3:
        return {"days": int(len(r)), "note": "not in data"}
    ex = r - rf.reindex(r.index).fillna(0.0)
    yrs = len(r) / 252
    w = np.where(r.index >= pd.Timestamp(SPEC["recent_from"]), SPEC["recent_weight"], 1.0)
    m = np.average(ex, weights=w)
    wsh = float(m / math.sqrt(np.average((ex - m) ** 2, weights=w)) * math.sqrt(252))
    sh = float(ex.mean() / ex.std() * math.sqrt(252))
    h = len(ex) // 2
    halves = [round(float(x.mean() / x.std() * math.sqrt(252)), 3) for x in (ex.iloc[:h], ex.iloc[h:])]
    rec = ex[ex.index >= pd.Timestamp(SPEC["recent_from"])]
    eq = (1 + r).cumprod()
    spy_r = spy.reindex(r.index)
    spy_eq = (1 + spy_r.fillna(0.0)).cumprod()
    return {"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "years": round(yrs, 1),
            "weighted_sharpe": round(wsh, 3), "sharpe": round(sh, 3), "t": round(sh * math.sqrt(yrs), 2), "halves_sharpe": halves,
            "sharpe_2020_23": round(float(rec.mean() / rec.std() * math.sqrt(252)), 3) if len(rec) > 252 else None,
            "cagr": round(float(eq.iloc[-1] ** (1 / yrs) - 1), 4), "spy_cagr": round(float(spy_eq.iloc[-1] ** (1 / yrs) - 1), 4),
            "vol": round(float(r.std() * math.sqrt(252)), 4), "max_dd": round(float((eq / eq.cummax().clip(lower=1.0) - 1).min()), 4),
            "corr_spy": round(float(r.corr(spy_r)), 3), "skew": float(ex.skew()), "kurt": float(ex.kurt() + 3), "n": int(len(ex)),
            "years_ret": yearly(r)}


def deflated(st: dict, sr_var_annual: float) -> float | None:
    """Deflated Sharpe ratio: P(true Sharpe > the best of N unskilled trials), daily units."""
    if "sharpe" not in st:
        return None
    n, N = st["n"], trials()
    sr = st["sharpe"] / math.sqrt(252)
    v = max(sr_var_annual, 1e-4) / 252
    g, nd = 0.5772156649, NormalDist()
    sr0 = math.sqrt(v) * ((1 - g) * nd.inv_cdf(1 - 1 / N) + g * nd.inv_cdf(1 - 1 / (N * math.e)))
    den = 1 - st["skew"] * sr + (st["kurt"] - 1) / 4 * sr ** 2
    return round(nd.cdf((sr - sr0) * math.sqrt(n - 1) / math.sqrt(max(den, 1e-9))), 3)


def montecarlo(r: pd.Series, rf: pd.Series) -> dict:
    mc = SPEC["montecarlo"]
    r = r.dropna()
    x, f = r.to_numpy(), rf.reindex(r.index).fillna(0.0).to_numpy()
    rng = np.random.default_rng(mc["seed"])
    nb = math.ceil(mc["days"] / mc["block"])
    ix = (rng.integers(0, len(x) - mc["block"], size=(mc["paths"], nb))[:, :, None] + np.arange(mc["block"])).reshape(mc["paths"], -1)[:, :mc["days"]]
    ex = x[ix] - f[ix]
    sh = ex.mean(axis=1) / ex.std(axis=1) * math.sqrt(252)
    eq = np.cumprod(1 + x[ix], axis=1)
    dd = (eq / np.maximum.accumulate(np.maximum(eq, 1.0), axis=1) - 1).min(axis=1)
    return {"median_sharpe_5y": round(float(np.median(sh)), 2), "p_sharpe_ge_1_2": round(float((sh >= 1.2).mean()), 3),
            "p_loss_5y": round(float((eq[:, -1] < 1).mean()), 3), "dd_5y_p5": round(float(np.percentile(dd, 5)), 3),
            "growth_5y_p50": round(float(np.median(eq[:, -1])), 3)}


def grade(st: dict, mc: dict, bar: float, rg: dict) -> dict:
    p, c = SPEC["pass"], SPEC["candidate"]
    ch = {"sharpe": st["weighted_sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
          "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar,
          "montecarlo": mc["median_sharpe_5y"] >= p["mc_median_sharpe_5y"] and mc["p_loss_5y"] <= p["mc_p_loss_5y"]}
    cand = st["weighted_sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"] and bool(rg.get("robust"))
    tier = ("passes" if all(ch.values()) else "kept" if st["weighted_sharpe"] >= SPEC["keeper"]["sharpe"] and st["t"] >= bar
            else "close to goal" if st["weighted_sharpe"] >= SPEC["close_to_goal"]["sharpe"] and st["t"] >= SPEC["close_to_goal"]["t"]
            else "candidate" if cand else "below")
    return {"checks": ch, "verdict": "passes" if all(ch.values()) else "fails", "tier": tier, "candidate": cand}


# ---------------------------------------------------------------- study

def study(close: pd.DataFrame, tb: pd.Series, slope: pd.Series, ff: pd.DataFrame, mom: pd.DataFrame) -> dict:
    end = pd.Timestamp(SPEC["search_end"])
    close, tb, slope = close[close.index <= end], tb[tb.index <= end], slope[slope.index <= end]
    ff, mom = ff[ff.index <= end], mom[mom.index <= end]
    close = close[close["SPY"].notna()]
    idx = close.index
    rf = tb.reindex(idx).ffill().fillna(0.0) / 252
    spy = close["SPY"].pct_change(fill_method=None)
    g, cv = SPEC["gold_tsmom"], SPEC["curve_term"]
    books = {**factor_books(ff.join(mom, how="outer"), idx, rf),
             "gold_tsmom": gold_book(close["GLD"], rf, g["look_months"]),
             "curve_term": curve_book(close["IEF"], slope, rf, cv["median_years"])}
    neigh = {f"gold_tsmom_{m}m": gold_book(close["GLD"], rf, m) for m in g["neighbours"]}
    neigh.update({f"curve_term_{y}y": curve_book(close["IEF"], slope, rf, y) for y in cv["neighbours"]})
    B = pd.DataFrame(books)
    X = context_inputs(close, tb, slope)
    mult = context_mult(B, X, rf)
    mixes = {}
    for name, m in SPEC["mixes"].items():
        for lvl, (tv, gc) in ((k, (v["target_vol"], v["gross_cap"])) for k, v in SPEC["risk_levels"].items()):
            out = ctx_mix(B, rf, mult, tv, gc) if m["context"] else B14.mix(B, rf, SPEC["blend"], "inverse_vol", tv, gc)
            r = out["ret"]
            mixes[f"{name}_{lvl}"] = r[r.index >= r.dropna().index[0]]
    allres = {**books, **neigh, **mixes}
    stats = {k: evaluate(v, rf, spy) for k, v in allres.items()}
    srs = [s["sharpe"] for s in stats.values() if "sharpe" in s]
    sr_var = float(np.var(srs)) if len(srs) > 1 else 0.0
    bar = ledger_bar()
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": trials(), "ledger_t_bar": bar,
           "search_end": SPEC["search_end"], "results": {}, "neighbourhood": {},
           "corr_matrix": pd.DataFrame(books).corr().round(2).to_dict(),
           "context_mult_last": mult.iloc[-1].round(2).to_dict() if len(mult) else {},
           "context_mult_mean_abs_tilt": round(float((mult - 1).abs().to_numpy().mean()), 3)}
    for k, st in stats.items():
        if "note" in st:
            res["results"][k] = st
            continue
        mc = montecarlo(allres[k], rf)
        rg = regime_score(allres[k], rf, spy)
        res["results"][k] = {**st, "montecarlo": mc, "regimes": rg, "deflated_sharpe": deflated(st, sr_var), **grade(st, mc, bar, rg),
                             "beats_spy_return": bool(st["cagr"] > st["spy_cagr"]),
                             "paper_factor": k in SPEC["factors"]}
    for base, keys in (("gold_tsmom", ["gold_tsmom"] + [f"gold_tsmom_{m}m" for m in g["neighbours"]]),
                       ("curve_term", ["curve_term"] + [f"curve_term_{y}y" for y in cv["neighbours"]])):
        vals = [res["results"][k].get("weighted_sharpe") for k in keys if "weighted_sharpe" in res["results"][k]]
        med = float(np.median(vals)) if vals else None
        res["neighbourhood"][base] = {"values": dict(zip(keys, vals)), "median": med,
                                      "stable": bool(med is not None and med >= SPEC["candidate"]["sharpe"])}
        if base in res["results"] and not res["neighbourhood"][base]["stable"]:
            res["results"][base]["candidate"] = False
            if res["results"][base]["tier"] == "candidate":
                res["results"][base]["tier"] = "below (neighbourhood unstable)"
    res["_series"] = allres
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/laptop_batch16.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 16 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    folder.mkdir(parents=True, exist_ok=True)
    res_file = folder / "batch16.json"
    if res_file.exists():
        sys.exit("batch 16 already ran; a rerun would be a new trial. Register a new batch instead")
    close = LD.closes(["SPY", "GLD", "IEF", "^VIX"], refresh=True)
    slope = (LD.fred("DGS10", refresh=True) - LD.fred("DGS2", refresh=True)).dropna()
    res = study(close, LD.tbill(refresh=True), slope, LD.french("ff5", refresh=True), LD.french("mom", refresh=True))
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch16_{k}.csv", header=True)
    keys = ("from", "years", "weighted_sharpe", "sharpe", "sharpe_2020_23", "t", "halves_sharpe", "cagr", "spy_cagr",
            "beats_spy_return", "vol", "max_dd", "corr_spy", "deflated_sharpe", "montecarlo", "checks", "tier", "paper_factor")
    rkeys = ("pos_share", "stress_pos_share", "worst_window", "worst_excess", "down_beta", "robust")
    print(json.dumps({"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"],
                      "neighbourhood": res["neighbourhood"], "context_mean_abs_tilt": res["context_mult_mean_abs_tilt"]}, default=str))
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}, "regimes": {x: v.get("regimes", {}).get(x) for x in rkeys}}, default=str))
    print("CORR " + json.dumps(res["corr_matrix"]))
    print("YEARS " + json.dumps({k: v.get("years_ret") for k, v in res["results"].items()}))


if __name__ == "__main__":
    main()
