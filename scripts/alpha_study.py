"""Returns and alpha study (docs/26-alpha-study.md). Run once, on the TEST copy, outside the live pass:

    cd ~/abg-next && nohup .venv/bin/python scripts/alpha_study.py > ~/alpha_study.log 2>&1 &

Three parts, every one scored the same way (full period, in-sample before 2021, out-of-sample 2021 on):

A. Engine variants of the current system, each with the anchored walk-forward:
   M1 crisis mode off (F4), M2 no trend pullback, M3 no volatility target (full exposure, still capped at 1x),
   M4 momentum-heavy fixed weights, M5 everything together (M4 + crisis off + no vol target + F3).
B. "Stay in the market" blends of each engine curve with SPY: idle cash put in SPY (no leverage),
   50/50 with SPY, and SPY plus the system as an overlay (needs leverage; financed at the cash ETF's return).
C. Pre-registered alpha candidates on the same stock universe, parameters fixed from the literature before
   looking at any result (no tuning): 12-1 momentum, low volatility, 52-week high, 1-week reversal,
   momentum + low volatility, momentum with a SPY trend filter, and three SPY timing rules
   (10-month average, volatility-managed, turn of the month).

It writes ~/alpha_study.json and prints a compact summary. Nothing is posted or saved to the desk. It
refuses the live data directory. Every number is computed here. Research, not advice.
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
from strategy_audit import SPLIT_YEAR, _f, eq_block, log, summary, years_of  # noqa: E402

OUT = Path.home() / "alpha_study.json"
F3_OV = {"regime.vol_high_pct": 1.01}            # F3 from the Phase 3 audit
TREND_OFF_GRID = {"books.xs_momentum.top_n": [10, 20]}   # rsi_pullback does nothing when trend pullback is off
MOM_W = {"xs_momentum": 0.5, "dual_momentum": 0.3, "mean_reversion": 0.2}
VARIANTS = {
    "M1_no_crisis": ("crisis mode off (F4)", {"stress.enabled": False}),
    "M2_no_trend": ("trend pullback off", {"books.trend_pullback.enabled": False}),
    "M3_no_vol_target": ("no volatility target (exposure up to the 1x gross cap)", {"allocation.vol_target": None}),
    "M4_momentum_heavy": ("fixed weights 12-1 50%, dual 30%, MR 20%, trend off (weights chosen AFTER the audit)",
                          {"allocation.method": "fixed", "allocation.fixed_weights": MOM_W,
                           "books.trend_pullback.enabled": False}),
    "M5_all": ("M4 + crisis off + no vol target + F3 (chosen AFTER the audit)",
               {"allocation.method": "fixed", "allocation.fixed_weights": MOM_W, "books.trend_pullback.enabled": False,
                "stress.enabled": False, "allocation.vol_target": None, **F3_OV}),
}
TOP = 0.20      # top quintile, equal weight
LAG = 2         # weights set at close d, bought at close d+1, first return earned on d+2 (conservative)


# ------------------------------------------------------------------ scoring a daily return series
def stats_block(ret: pd.Series, spy: pd.Series, cash: pd.Series) -> dict:
    ret = ret.dropna()
    out = {}
    for name, a, b in (("all", None, None), ("is", None, f"{SPLIT_YEAR - 1}-12-31"), ("oos", f"{SPLIT_YEAR}-01-01", None)):
        r = ret
        if a:
            r = r[r.index >= pd.Timestamp(a)]
        if b:
            r = r[r.index <= pd.Timestamp(b)]
        if len(r) < 60:
            out[name] = None
            continue
        eq = (1 + r).cumprod()
        e = eq_block(pd.concat([pd.Series([1.0], index=[r.index[0] - pd.Timedelta(days=1)]), eq]))
        # alpha and beta vs SPY, both in excess of cash, daily OLS
        x = (spy.reindex(r.index) - cash.reindex(r.index)).fillna(0)
        y = r - cash.reindex(r.index).fillna(0)
        vx = float(x.var())
        beta = float(((x - x.mean()) * (y - y.mean())).mean() / vx) if vx > 0 else float("nan")
        res = y - beta * x
        a_d = float(res.mean())
        se = float(res.std(ddof=1) / math.sqrt(len(res))) if len(res) > 2 else float("nan")
        e.update({"beta": _f(beta, 2), "alpha_ann": _f(a_d * 252), "alpha_t": _f(a_d / se, 2) if se > 0 else None})
        out[name] = e
    out["years"] = years_of((1 + ret).cumprod())
    return out


# ------------------------------------------------------------------ part A: engine curves
def engine_curve(res: dict) -> pd.DataFrame:
    e = res["equity"]
    return pd.DataFrame({"ret": e["equity"].pct_change(), "gross": e.get("gross", pd.Series(1.0, index=e.index))})


def wf_curve(lab, cfg: dict, per_year: list) -> pd.DataFrame:
    """Re-run each walk-forward test year with the parameters it chose, stitched into one daily series."""
    from abg.tradebook.common.config import with_overrides
    parts = []
    for p in per_year:
        y = p.get("year")
        res = lab.run(with_overrides(cfg, p.get("params") or {}), f"{y}-01-01", f"{y}-12-31")
        parts.append(engine_curve(res).iloc[1:])
    return pd.concat(parts) if parts else pd.DataFrame(columns=["ret", "gross"])


def blends(cur: pd.DataFrame, spy: pd.Series, cash: pd.Series, cost: float) -> dict:
    r = cur["ret"].fillna(0)
    g = cur["gross"].clip(lower=0).shift(1).fillna(0)
    s = spy.reindex(r.index).fillna(0)
    k = cash.reindex(r.index).fillna(0)
    idle = (1 - g).clip(lower=0, upper=1)
    idle_cost = idle.diff().abs().fillna(idle.iloc[0] if len(idle) else 0) * cost
    return {"idle_cash_in_spy": r + idle * s - idle_cost,
            "half_spy": 0.5 * r + 0.5 * s,
            "spy_plus_overlay": s - k + r}


# ------------------------------------------------------------------ part C: factor candidates
def rebal_days(idx: pd.DatetimeIndex, freq: str) -> pd.DatetimeIndex:
    key = idx.to_period("M") if freq == "M" else idx.to_period("W")
    s = pd.Series(idx, index=idx)
    return pd.DatetimeIndex(s.groupby(key).last().values)


def top_weights(score: pd.DataFrame, univ: pd.DataFrame, days: pd.DatetimeIndex) -> pd.DataFrame:
    W = pd.DataFrame(np.nan, index=score.index, columns=score.columns)
    for d in days:
        sc = score.loc[d].where(univ.loc[d])
        sc = sc.dropna()
        if len(sc) < 20:
            W.loc[d] = 0.0
            continue
        n = max(int(len(sc) * TOP), 1)
        pick = sc.nlargest(n).index
        row = pd.Series(0.0, index=score.columns)
        row[pick] = 1.0 / n
        W.loc[d] = row
    return W.ffill().fillna(0.0)


def run_weights(W: pd.DataFrame, R: pd.DataFrame, cost: float) -> tuple[pd.Series, float]:
    Wl = W.shift(LAG).fillna(0.0)
    gross_ret = (Wl * R.fillna(0.0)).sum(axis=1)
    turn = Wl.diff().abs().sum(axis=1).fillna(Wl.abs().sum(axis=1))
    years = max(len(W) / 252, 1e-9)
    return gross_ret - turn * cost, float(turn.sum() / years)


def candidate_returns(panel, c: dict, start, cash: pd.Series, cost: float, t0: float | None = None) -> tuple[dict, dict]:
    """Part C: daily returns of each pre-registered candidate from `start`, and its turnover per year."""
    close = panel.close
    rets = close.pct_change()
    bench = c["benchmark"]
    t0 = t0 or time.time()

    def clip(x):
        return x[x.index >= start]

    non = set(c["non_stock_tickers"]) | {bench}
    stocks = [t for t in close.columns if t not in non]
    C_ = close[stocks]
    V_ = panel.volume[stocks]
    Rs = rets[stocks]
    adv = (C_ * V_).rolling(20, min_periods=15).mean()
    elig = panel.eligible.reindex(index=close.index, columns=stocks).fillna(False).astype(bool)
    univ = elig & (C_ >= 5) & (adv >= 20e6) & (C_.rolling(252, min_periods=252).count() >= 252)
    mdays = rebal_days(close.index[close.index >= start - pd.Timedelta(days=40)], "M")
    wdays = rebal_days(close.index[close.index >= start - pd.Timedelta(days=10)], "W")
    mom = C_.shift(21) / C_.shift(252) - 1
    vol = Rs.rolling(252, min_periods=200).std()
    hi52 = C_ / C_.rolling(252, min_periods=200).max()
    rev = -(C_ / C_.shift(5) - 1)
    combo = mom.rank(axis=1, pct=True) + (-vol).rank(axis=1, pct=True)
    cands, turnover = {}, {}

    def add(name, W):
        r, t = run_weights(W, Rs, cost)
        cands[name], turnover[name] = clip(r), _f(t, 1)
        log("candidate", name, f"{time.time() - t0:.0f}s")

    ew = univ.astype(float).div(univ.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    ew_m = pd.DataFrame(np.nan, index=ew.index, columns=ew.columns)
    ew_m.loc[mdays] = ew.loc[mdays]
    add("ref_equal_weight_universe", ew_m.ffill().fillna(0.0))
    add("C1_momentum_12_1", top_weights(mom, univ, mdays))
    add("C2_low_volatility", top_weights(-vol, univ, mdays))
    add("C3_52_week_high", top_weights(hi52, univ, mdays))
    add("C4_1_week_reversal", top_weights(rev, univ, wdays))
    add("C5_momentum_plus_low_vol", top_weights(combo, univ, mdays))
    # C6: momentum only while SPY is above its 10-month average at the month end, else cash
    spx = close[bench]
    me = spx.loc[mdays]
    above = (me > me.rolling(10, min_periods=10).mean()).reindex(close.index).ffill().fillna(False).astype(bool)
    Wm = top_weights(mom, univ, mdays)
    w6 = Wm.mul(above.astype(float), axis=0)
    r6, t6 = run_weights(w6, Rs, cost)
    cash_l = cash * (1 - above.astype(float).shift(LAG).fillna(0))
    cands["C6_momentum_with_trend_filter"], turnover["C6_momentum_with_trend_filter"] = clip(r6 + cash_l), _f(t6, 1)
    # SPY timing rules
    spy_df = pd.DataFrame({bench: rets[bench]})

    def spy_rule(name, w: pd.Series, cap_note=None):
        wl = w.shift(LAG).fillna(0.0)
        turn = wl.diff().abs().fillna(wl.abs())
        r = wl * spy_df[bench].fillna(0) + (1 - wl).clip(lower=0) * cash - (wl - 1).clip(lower=0) * cash - turn * cost
        cands[name], turnover[name] = clip(r), _f(float(turn.sum() / max(len(w) / 252, 1e-9)), 1)

    spy_rule("T1_spy_10_month_average", above.astype(float))
    rv = rets[bench].rolling(21).std() * math.sqrt(252)
    tgt = 0.15
    wv = (tgt / rv).where(close.index.isin(mdays)).ffill()
    spy_rule("T2_spy_vol_managed_cap_1x", wv.clip(upper=1.0))
    spy_rule("T3_spy_vol_managed_cap_1_5x_LEVER", wv.clip(upper=1.5))
    # turn of the month: hold SPY for the last session and the first 3 of the next month (calendar, known ahead)
    per = close.index.to_period("M")
    pos = pd.Series(range(len(close.index)), index=close.index)
    first = pos.groupby(per).transform("min")
    lastp = pos.groupby(per).transform("max")
    tom = ((pos - first) < 3) | (pos == lastp)
    w_tom = tom.astype(float).shift(-LAG).fillna(0.0)          # so that after the LAG the held days are exactly tom
    spy_rule("T4_spy_turn_of_month", w_tom)

    return cands, turnover


def main() -> None:
    from abg.config import Settings
    from abg.stocks.config import build_config
    from abg.stocks.research import DEFAULT_GRID, Lab, walk_forward
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
    from abg.tradebook.common.config import with_overrides

    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    t0 = time.time()
    store = BarStore.from_settings(s)
    u = Universe.load(store)
    c = copy.deepcopy(build_config(s, u))
    c["non_stock_tickers"] = sorted(set(c.get("non_stock_tickers", [])) | set(u.non_stock()))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        panel = store.panel(u.core(), benchmark=c["benchmark"], start=c.get("panel_start"),
                            min_bars=int(c.get("min_bars", 250)), warn=False)
    last = panel.dates[-1]
    c["start"] = str(max(last - pd.DateOffset(years=10), pd.Timestamp(c.get("start") or panel.dates[0]),
                         panel.dates[0] + pd.DateOffset(years=1)).date())
    start = pd.Timestamp(c["start"])
    bench = c["benchmark"]
    close = panel.close
    rets = close.pct_change()
    spy = rets[bench]
    cash_sym = next((x for x in ("BIL", "SHY") if x in close.columns and close[x].notna().sum() > 500), None)
    cash = rets[cash_sym].fillna(0) if cash_sym else pd.Series(0.0, index=close.index)
    co = c.get("costs") or {}
    cost = (float(co.get("slippage_bps", 5.0)) + float(co.get("commission_bps", 1.0))) / 1e4
    R = {"window": [c["start"], str(last.date())], "panel_names": len(panel.tickers), "cash_proxy": cash_sym or "not in data (0%)",
         "cost_per_side_bps": _f(cost * 1e4, 1), "split_year": SPLIT_YEAR}
    log("panel", len(panel.tickers), "names", R["window"], "cash", R["cash_proxy"])

    def clip(x):
        return x[x.index >= start]

    spy_c, cash_c = clip(spy), clip(cash)
    R["spy"] = stats_block(spy_c, spy_c, cash_c)

    # ---------------- A + B
    lab = Lab(c, panel)
    curves, A = {}, {}
    base = lab.run()
    curves["baseline"] = engine_curve(base)
    A["baseline"] = {"what": "the system as configured", "full": summary(base, panel),
                     "avg_gross": _f(clip(curves["baseline"]["gross"]).mean(), 3)}
    log("baseline", f"{lab.seconds:.0f}s")
    for key, (what, ov) in VARIANTS.items():
        res = lab.run(with_overrides(c, ov))
        curves[key] = engine_curve(res)
        A[key] = {"what": what, "overrides": ov, "full": summary(res, panel), "avg_gross": _f(clip(curves[key]["gross"]).mean(), 3)}
        log("full", key, f"{lab.seconds:.0f}s")

    reg_path = str(Path.home() / "alpha_wf_trials.csv")
    wf_curves = {}
    prior = Path.home() / "phase3_audit.json"
    base_py = None
    if prior.exists():
        try:
            base_py = json.loads(prior.read_text())["walk_forward"]["baseline"]
        except (KeyError, ValueError):
            base_py = None
    if not base_py or not base_py.get("per_year"):
        base_py = walk_forward(Lab(c, panel), DEFAULT_GRID, first_test_year=SPLIT_YEAR, registry=reg_path)
    A["baseline"]["wf"] = {k: base_py.get(k) for k in ("oos", "positive_years", "per_year", "skipped")}
    if base_py.get("per_year"):
        wf_curves["baseline"] = wf_curve(Lab(c, panel), c, base_py["per_year"])
    for key, (what, ov) in VARIANTS.items():
        cfg = with_overrides(c, ov)
        grid = TREND_OFF_GRID if ov.get("books.trend_pullback.enabled") is False else DEFAULT_GRID
        wf = walk_forward(Lab(cfg, panel), grid, first_test_year=SPLIT_YEAR, registry=reg_path)
        A[key]["wf"] = {k: wf.get(k) for k in ("oos", "positive_years", "per_year", "skipped")}
        A[key]["wf"]["grid"] = grid
        if wf.get("per_year"):
            wf_curves[key] = wf_curve(Lab(cfg, panel), cfg, wf["per_year"])
        log("wf", key, f"{time.time() - t0:.0f}s")
    R["engine"] = A

    B = {}
    for key, cur in curves.items():
        B[key] = {}
        for bname, r in blends(cur, spy, cash, cost).items():
            B[key][bname] = {"full": stats_block(clip(r), spy_c, cash_c)}
            if key in wf_curves:
                rw = blends(wf_curves[key], spy, cash, cost)[bname]
                B[key][bname]["wf_oos"] = stats_block(rw, spy, cash)["all"]
        B[key]["engine_wf_oos"] = stats_block(wf_curves[key]["ret"].fillna(0), spy, cash)["all"] if key in wf_curves else None
    R["blends"] = B
    log("blends", f"{time.time() - t0:.0f}s")

    cands, turnover = candidate_returns(panel, c, start, cash, cost, t0)

    n_trials = len([k for k in cands if not k.startswith("ref_")])
    z_bonf = NormalDist().inv_cdf(1 - 0.05 / (2 * n_trials))
    R["candidates"] = {k: {"stats": stats_block(v, spy_c, cash_c), "turnover_per_year": turnover[k]} for k, v in cands.items()}
    R["multiple_testing"] = {"candidates": n_trials, "alpha_t_needed_5pct_bonferroni": _f(z_bonf, 2),
                             "engine_wf_trials_logged": sum(1 for _ in open(reg_path)) - 1 if Path(reg_path).exists() else None}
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

    print("== data", json.dumps({k: R[k] for k in ("window", "panel_names", "cash_proxy", "cost_per_side_bps")}))
    print("== SPY  all", row(R["spy"]["all"]), "| is", row(R["spy"]["is"]), "| oos", row(R["spy"]["oos"]))
    print("== A engine: full | IS | OOS | WF OOS | avg gross")
    for k, v in R["engine"].items():
        f = v["full"]
        wf = (v.get("wf") or {}).get("oos") or {}
        wfs = f"{_pct(wf.get('cagr'))} sh {_f(wf.get('sharpe'), 2)} dd {_pct(wf.get('max_drawdown'))}" if wf else "n/a"
        print(f"{k} | {row(f['all'])} | {row(f['is'])} | {row(f['oos'])} | WF {wfs} pos {_f((v.get('wf') or {}).get('positive_years'), 2)} | g {v.get('avg_gross')}")
    print("== B blends: full | IS | OOS | WF OOS")
    for k, v in R["blends"].items():
        for b, x in v.items():
            if b == "engine_wf_oos":
                continue
            print(f"{k}+{b} | {row(x['full']['all'])} | {row(x['full']['is'])} | {row(x['full']['oos'])} | WF {row(x.get('wf_oos'))}")
    print("== C candidates: full | IS | OOS | turnover/yr")
    for k, v in R["candidates"].items():
        st = v["stats"]
        print(f"{k} | {row(st['all'])} | {row(st['is'])} | {row(st['oos'])} | {v['turnover_per_year']}")
        print("   years", json.dumps(st["years"], separators=(",", ":")))
    print("== multiple testing", json.dumps(R["multiple_testing"]))


def _pct(x):
    return "n/a" if x is None else f"{100 * x:.2f}%"


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--print":
        print_summary(json.loads(OUT.read_text()))
    else:
        main()
