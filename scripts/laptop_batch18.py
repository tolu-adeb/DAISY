"""Batch 18 (docs/29, "Batch 18: context allocator"), laptop route, protocol v3. Registered before it runs.

Toluwani (Dec 4 9:48 AM ET): by "mixes" he means a desk that leans into or out of the strategies we have logged according
to what the market is doing, not fixed weights; test that first. Kept small and rule-like:
  state      at each month-end close, 4 market states from two switches: fear (VIX above its 1-year median) and trend
             (SPY above its 200-day average)
  allocator  for each logged book, its monthly excess-return Sharpe per state and overall, on past data only (recency
             weights: before 2020 x1, 2020-23 x2, 2024 on x3); the state value shrunk half-way to the overall one. GENTLE
             TILT (Toluwani 9:50 AM: no all-in switches): each book keeps its inverse-vol weight times 1 + 0.5*tanh(state
             Sharpe - overall Sharpe), so between 0.5x and 1.5x (about 60/40 to 40/60 between two books); never zero.
             Then scaled to the risk level (10% vol gross to 2x; 15% vol gross to 3x).
  neighbourhood  tilt strength 0.25 and 0.75 also run (counted); the allocator only counts as better if the median of the
             three beats the fixed mix too.
  adoption   report only until Toluwani reviews; the allocator replaces fixed weights only if, on the walk-forward
             record, it beats the fixed mix by at least 0.05 weighted Sharpe at both risk levels, on both unseen halves,
             and in the neighbourhood median. Otherwise fixed weights stay.
Compared with: the fixed inverse-vol mix of the same books (batch 3's rule), and batch 16's ridge context tilt (4 inputs).
Books: the 12 logged ETF books (scripts/laptop_recheck.py's set). Caveat recorded up front: these books were themselves
chosen with data to mid-2025, so the allocator's record is not free of that selection; the allocator's own fitting is.
Protocol v3 exam:
  walk-forward  refit each January on data before that year, trade the year unchanged; scored record 2006 to the last bar
  pass          weighted Sharpe >= 1.2, halves >= 0.8, worst drop >= -15%, t at the ledger bar, Sharpe above SPY's on the same
                days and on 2024-on alone, Monte Carlo gate, regime test (candidate rule)
  unseen books  the books split in two by a hash of the name (fixed): the allocator must beat the fixed mix on BOTH halves
                and reach weighted Sharpe 0.4 on each
Trials: allocator v10/v15, neighbours (2), ridge tilt v10/v15, allocator on each half (2) = 8 (166 -> 174).

  python scripts/laptop_batch18.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch18.json and batch18_<name>.csv. Research, not advice.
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
from etf_books_batch import drift_book, period_end, yearly  # noqa: E402
import laptop_batch14 as B14  # noqa: E402
import laptop_batch16 as B16  # noqa: E402
import laptop_data as LD  # noqa: E402
import laptop_recheck as RC  # noqa: E402
from laptop_regimes import regime_score  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch18", "protocol": "v3 (walk-forward yearly, recency x1/x2/x3, unseen-books half, regime, SPY floor)",
    "books": RC.BOOKS, "state": {"vix_median_days": 252, "spy_ma_days": 200}, "shrink": 0.5, "tilt": 0.5,
    "tilt_neighbours": [0.25, 0.75], "adopt_margin": 0.05,
    "recency": {"2020-01-01": 2.0, "2024-01-01": 3.0}, "walk_forward_from": 2006, "min_train_months": 60,
    "risk_levels": B14.SPEC["risk_levels"], "blend": {**B14.SPEC["blend"], "min_books": 2},
    "pass": {**B16.SPEC["pass"], "beat_spy_sharpe": True, "beat_spy_sharpe_2024_on": True},
    "unseen": {"split": "sha256(name) last hex digit even/odd", "min_weighted_sharpe": 0.4},
    "ledger": {"before": 166, "this_batch": 8, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 18 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def trials() -> int:
    return SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]


def ledger_bar() -> float:
    return round(NormalDist().inv_cdf(1 - SPEC["ledger"]["alpha"] / (2 * trials())), 2)


def rec_weight(idx: pd.DatetimeIndex) -> np.ndarray:
    w = np.ones(len(idx))
    for d, v in SPEC["recency"].items():
        w[idx >= pd.Timestamp(d)] = v
    return w


def states(close: pd.DataFrame) -> pd.Series:
    s = SPEC["state"]
    vix, spy = close["^VIX"], close["SPY"]
    fear = vix > vix.rolling(s["vix_median_days"], min_periods=200).median()
    trend = spy > spy.rolling(s["spy_ma_days"], min_periods=180).mean()
    st = 2 * fear.astype(int) + trend.astype(int)
    return st.where(vix.rolling(252, min_periods=200).median().notna() & spy.rolling(200, min_periods=180).mean().notna())


def monthly_table(books: pd.DataFrame, rf: pd.Series) -> tuple[pd.DatetimeIndex, pd.DataFrame]:
    """Month-end decision dates and each book's excess return over the following month (NaN if not finished)."""
    pe = np.flatnonzero(period_end(books.index, "month"))
    ex = books.sub(rf.reindex(books.index).fillna(0.0), axis=0)
    me = books.index[pe]
    nxt = pd.DataFrame({k: [ex[k].iloc[pe[j] + 1:pe[j + 1] + 1].sum(min_count=15) if j + 1 < len(pe) else np.nan
                            for j in range(len(pe))] for k in books.columns}, index=me)
    return me, nxt


def wsharpe(x: pd.Series, w: np.ndarray) -> float | None:
    ok = x.notna().to_numpy()
    if ok.sum() < 12:
        return None
    xv, wv = x.to_numpy()[ok], w[ok]
    m = np.average(xv, weights=wv)
    sd = math.sqrt(np.average((xv - m) ** 2, weights=wv))
    return m / sd * math.sqrt(12) if sd > 0 else None


def allocator_weights(books: pd.DataFrame, rf: pd.Series, st: pd.Series, tilt: float | None = None) -> pd.DataFrame:
    """Walk-forward: decisions dated in year Y use a state map fitted on decisions whose outcome month ended before Y."""
    me, nxt = monthly_table(books, rf)
    stm = st.reindex(me)
    tilt = SPEC["tilt"] if tilt is None else tilt
    mult = pd.DataFrame(np.nan, index=me, columns=books.columns)
    for Y in range(SPEC["walk_forward_from"], me[-1].year + 1):
        train = me[(me < pd.Timestamp(f"{Y - 1}-12-01"))]             # Nov Y-1 decision's month ends by Dec Y-1
        dec = me[me.year == Y]
        if len(dec) == 0:
            continue
        w = rec_weight(train)
        fit = {}
        for k in books.columns:
            y = nxt.loc[train, k]
            if y.notna().sum() < SPEC["min_train_months"]:
                continue
            overall = wsharpe(y, w)
            if overall is None:
                continue
            per = {}
            for s in range(4):
                m = (stm.loc[train] == s).to_numpy()
                v = wsharpe(y[m], w[m]) if m.sum() >= 12 else None
                per[s] = (SPEC["shrink"] * (v if v is not None else overall) + (1 - SPEC["shrink"]) * overall)
            fit[k] = (per, overall)
        for d in dec:
            s = stm.get(d)
            if pd.isna(s):
                continue
            for k, (per, overall) in fit.items():
                mult.loc[d, k] = 1 + tilt * math.tanh(per[int(s)] - overall)
    return mult


def scaled_mix(books: pd.DataFrame, rf: pd.Series, score: pd.DataFrame | None, tv: float, gc: float) -> pd.DataFrame:
    """Weights proportional to score / trailing vol (score None: 1 / vol = batch 3's inverse vol), scaled to tv, capped."""
    b = SPEC["blend"]
    ex = books.sub(rf.reindex(books.index).fillna(0.0), axis=0)
    tgt = pd.DataFrame(np.nan, index=books.index, columns=books.columns)
    win = b["vol_window"]
    for i in np.flatnonzero(period_end(books.index, "month")):
        d = books.index[i]
        x = ex.iloc[max(0, i - win + 1):i + 1]
        x = x.loc[:, x.notna().sum() >= win * 0.95].dropna()
        x = x.loc[:, x.std() > 0]
        if x.shape[1] < b["min_books"] or len(x) < win * 0.9:
            continue
        v = x.std() * math.sqrt(252)
        if score is None:
            raw = 1 / v
        else:
            if d not in score.index or score.loc[d].isna().all():
                continue
            raw = (score.loc[d].reindex(x.columns).fillna(1.0)) / v
        if raw.sum() <= 0:
            tgt.iloc[i] = 0.0
            continue
        w = raw / raw.sum()
        w = w[w > 0]
        e = math.sqrt(float(w @ (x[w.index].cov() * 252) @ w))
        w = w * tv / e
        w = w * min(1.0, gc / w.abs().sum())
        tgt.iloc[i] = w.reindex(books.columns).fillna(0.0).to_numpy()
    return drift_book(books, tgt, rf, {c: b["rebalance_bps"] for c in books.columns}, {"default": 0.0}, b["spread_pa"], lag=1)


def score_v3(r: pd.Series, rf: pd.Series, spy: pd.Series, rsp: pd.Series | None, bar: float) -> dict:
    r = r[r.index >= pd.Timestamp(f"{SPEC['walk_forward_from']}-01-01")].dropna()
    st = B16.evaluate(r, rf, spy)
    if "note" in st:
        return st
    ex = r - rf.reindex(r.index).fillna(0.0)
    w = rec_weight(r.index)
    m = np.average(ex, weights=w)
    st["weighted_sharpe"] = round(float(m / math.sqrt(np.average((ex - m) ** 2, weights=w)) * math.sqrt(252)), 3)
    sx = spy.reindex(r.index) - rf.reindex(r.index).fillna(0.0)
    ms = np.average(sx.fillna(0.0), weights=w)
    st["spy_weighted_sharpe"] = round(float(ms / math.sqrt(np.average((sx.fillna(0.0) - ms) ** 2, weights=w)) * math.sqrt(252)), 3)
    late = r.index >= pd.Timestamp("2024-01-01")
    st["sharpe_2024_on"] = round(float(ex[late].mean() / ex[late].std() * math.sqrt(252)), 3) if late.sum() > 60 else None
    st["spy_sharpe_2024_on"] = round(float(sx[late].mean() / sx[late].std() * math.sqrt(252)), 3) if late.sum() > 60 else None
    if rsp is not None:
        rx = (rsp.reindex(r.index) - rf.reindex(r.index).fillna(0.0)).dropna()
        st["equal_weight_sp500_sharpe"] = round(float(rx.mean() / rx.std() * math.sqrt(252)), 3) if len(rx) > 252 else None
    mc = B16.montecarlo(r, rf)
    rg = regime_score(r, rf, spy)
    gr = B16.grade(st, mc, bar, rg)
    fl = {"beats_spy_sharpe": st["weighted_sharpe"] > st["spy_weighted_sharpe"],
          "beats_spy_sharpe_2024_on": bool(st["sharpe_2024_on"] is not None and st["spy_sharpe_2024_on"] is not None
                                           and st["sharpe_2024_on"] > st["spy_sharpe_2024_on"])}
    gr["checks"].update(fl)
    if not all(gr["checks"].values()):
        gr["verdict"] = "fails"
        if gr["tier"] == "passes":
            gr["tier"] = "kept" if st["weighted_sharpe"] >= 1.0 else "close to goal"
    if not fl["beats_spy_sharpe"]:
        gr["candidate"] = False
        if gr["tier"] != "below":
            gr["tier"] = "below (SPY floor)"
    return {**st, "montecarlo": mc, "regimes": rg, **gr}


def study(close: pd.DataFrame, tb: pd.Series, slope: pd.Series) -> dict:
    close = close[close["SPY"].notna()]
    idx = close.index
    rf = tb.reindex(idx).ffill().fillna(0.0) / 252
    books = RC.all_books(close, rf)
    spy = books["SPY"]
    rsp = close["RSP"].pct_change(fill_method=None) if "RSP" in close else None
    st = states(close)
    bar = ledger_bar()
    out = {}
    alloc = allocator_weights(books, rf, st)
    X = B16.context_inputs(close, tb, slope)
    ridge = B16.context_mult(books, X, rf)
    for lvl, r in SPEC["risk_levels"].items():
        tv, gc = r["target_vol"], r["gross_cap"]
        out[f"fixed_mix_{lvl}"] = scaled_mix(books, rf, None, tv, gc)["ret"]
        out[f"allocator_{lvl}"] = scaled_mix(books, rf, alloc, tv, gc)["ret"]
        out[f"ridge_tilt_{lvl}"] = B16.ctx_mix(books, rf, ridge, tv, gc)["ret"]
    for tl in SPEC["tilt_neighbours"]:
        a = allocator_weights(books, rf, st, tl)
        out[f"allocator_tilt{tl}_v10"] = scaled_mix(books, rf, a, SPEC["risk_levels"]["v10"]["target_vol"], SPEC["risk_levels"]["v10"]["gross_cap"])["ret"]
    halves = {"A": [b for b in books.columns if int(hashlib.sha256(b.encode()).hexdigest()[-1], 16) % 2 == 0]}
    halves["B"] = [b for b in books.columns if b not in halves["A"]]
    unseen = {}
    for h, cols in halves.items():
        tv, gc = SPEC["risk_levels"]["v10"]["target_vol"], SPEC["risk_levels"]["v10"]["gross_cap"]
        a = allocator_weights(books[cols], rf, st)
        out[f"allocator_half{h}_v10"] = scaled_mix(books[cols], rf, a, tv, gc)["ret"]
        out[f"fixed_half{h}_v10"] = scaled_mix(books[cols], rf, None, tv, gc)["ret"]
        unseen[h] = cols
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": trials(), "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "halves": unseen, "results": {},
           "state_share": st.dropna().value_counts(normalize=True).round(3).sort_index().to_dict(),
           "allocator_mult_range": [round(float(np.nanmin(alloc.to_numpy())), 2), round(float(np.nanmax(alloc.to_numpy())), 2)],
           "allocator_mean_abs_tilt": round(float(np.nanmean(np.abs(alloc.to_numpy() - 1))), 3)}
    for k, r in out.items():
        res["results"][k] = score_v3(r, rf, spy, rsp, bar)
        res["results"][k]["years_ret"] = yearly(r[r.index >= pd.Timestamp(f"{SPEC['walk_forward_from']}-01-01")].dropna())
    ws = {k: v.get("weighted_sharpe") for k, v in res["results"].items()}
    res["unseen_check"] = {h: {"allocator": ws.get(f"allocator_half{h}_v10"), "fixed": ws.get(f"fixed_half{h}_v10"),
                               "ok": bool((ws.get(f"allocator_half{h}_v10") or -9) >= SPEC["unseen"]["min_weighted_sharpe"]
                                          and (ws.get(f"allocator_half{h}_v10") or -9) >= (ws.get(f"fixed_half{h}_v10") or 9) + SPEC["adopt_margin"])}
                           for h in halves}
    m = SPEC["adopt_margin"]
    neigh = [ws.get("allocator_v10")] + [ws.get(f"allocator_tilt{t}_v10") for t in SPEC["tilt_neighbours"]]
    res["adoption"] = {"v10": (ws.get("allocator_v10") or -9) >= (ws.get("fixed_mix_v10") or 9) + m,
                       "v15": (ws.get("allocator_v15") or -9) >= (ws.get("fixed_mix_v15") or 9) + m,
                       "neighbourhood_median": float(np.median([x for x in neigh if x is not None])) >= (ws.get("fixed_mix_v10") or 9) + m,
                       "unseen_halves": all(v["ok"] for v in res["unseen_check"].values())}
    res["adoption"]["allocator_beats_fixed"] = all(res["adoption"].values())
    res["_series"] = out
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/laptop_batch18.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 18 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    folder.mkdir(parents=True, exist_ok=True)
    res_file = folder / "batch18.json"
    if res_file.exists():
        sys.exit("batch 18 already ran; a rerun would be a new trial. Register a new batch instead")
    syms = sorted(set(RC.B9.SPEC["symbols"] + RC.B10.SPEC["symbols"] + RC.B12.SPEC["symbols"] + ["SPY", "TLT", "IEF", "LQD", "RSP"]))
    close = LD.closes(syms, refresh=True)
    slope = (LD.fred("DGS10", refresh=True) - LD.fred("DGS2", refresh=True)).dropna()
    res = study(close, LD.tbill(refresh=True), slope)
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch18_{k}.csv", header=True)
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "halves", "state_share",
                                          "allocator_mult_range", "allocator_mean_abs_tilt", "unseen_check", "adoption")}, default=str))
    keys = ("from", "weighted_sharpe", "spy_weighted_sharpe", "sharpe_2024_on", "spy_sharpe_2024_on", "equal_weight_sp500_sharpe",
            "t", "halves_sharpe", "cagr", "spy_cagr", "max_dd", "corr_spy", "montecarlo", "checks", "tier")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys},
                          "regimes": {x: v.get("regimes", {}).get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "robust")}}, default=str))
    print("YEARS " + json.dumps({k: v.get("years_ret") for k, v in res["results"].items()}))


if __name__ == "__main__":
    main()
